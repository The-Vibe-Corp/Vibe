# Independent Review — GH-320

## Summary

The functional implementation is correct and complete: the pause button is now a genuine toggle, the state is taken from the server response with a sound fallback, error paths are guarded, and the German status text is properly localized. No code defect or weakened test assertion was found.

Two **Medium** process/evidence gaps remain and block an unconditional PASS: (1) the required `verify.sh full` precondition (green or `BASELINE-OK`) was never reached in either authorized/supplied run, and its outcome is not recorded in the delivery record; (2) the required German Trillium work-package page does not exist.

Finding counts: **Critical 0 / High 0 / Medium 2 / Minor 0 required** (one optional suggestion).

---

## Change set reviewed

Starting commit `6815768`, branch `feature/m0p/gh-320`. I inspected each changed file by direct read and compared it to the scratch baseline at `.../vibe-GH-320-8kd8cbr2-baseline`:

- `bin/web/nova-project.js` — worktree vs. baseline (adds `pauseActive`, toggle action, `nvpSyncPauseBadge` expansion, `aria-pressed`/`data-state`, initial sync from `data.pause_after`).
- `bin/web/i18n-de-2.js` — worktree vs. baseline (exactly one new key: `"Pause nach Paket aktiv"` at line 488).
- `docs/import-manifest.json` — worktree vs. baseline: GH-320 work-package entry added; `i18n-de-2.js` 35413→35465 bytes and `nova-project.js` 40139→41064 bytes with new hashes. The +52 bytes for the i18n file matches the added line exactly.
- `tests/browser/test_project_ui.py` — baseline `PauseTest` contained only `test_pause_toggle_and_home_badge`; the two new cases are additive, no existing test or assertion was removed or weakened.
- `docs/features/GH-320.md` — new delivery record.

**Tool limit:** shell/Git execution was denied in this review session (`Permission denied: shell`). I therefore could not run `git status`/`git diff` or recompute SHA-256 values myself; I relied on the supplied change-set list as authoritative scope and verified each file against the baseline copy. Manifest hash correctness is supported by the supplied `quick` result, not independently recomputed by me.

---

## Acceptance criteria

### 1. Button toggles the pause status both ways — **PASS**
- **Location:** `bin/web/nova-project.js:46-61` (state + click handler), `:142-156` (`nvpSyncPauseBadge`), `:305` (initial sync).
- **Implementation evidence:** click now sends `{action: 'off'}` while active and `{action: 'request'}` otherwise. I verified `src/vibe/vibe_web.py:3347-3367` accepts both (`on/an/request` and `off/aus/cancel`) and always returns `pause_after`; no backend change was needed, as the delivery record states.
- **Verification evidence (supplied):** `PauseTest.test_pause_button_toggles_back_off` — 3/3 `PauseTest` OK; red phase failed with "Die Pause bleibt nach dem zweiten Klick aktiv". The test asserts real outcomes: pause file removed, badge gone, button label back to "Request pause"/"anfordern".

### 2. Correct localization (de/en) — **PASS**
- **Location:** `i18n-de-2.js:488`, `i18n-en-2.js:567`, `nova-project.js:146,152`.
- **Implementation evidence:** `tr()` falls back to English for missing German keys; adding the German key fixes the badge. The button uses `tr('Pause anfordern')` / `tr('Pause aufheben')`, both present in de-1/en-1 dictionaries. `el()` propagates `__i18n` to text nodes, so the badge also retranslates.
- **Verification evidence (supplied):** `test_pause_badge_text_is_german_in_german_mode` asserts both `assertIn("Pause nach Paket aktiv")` and `assertNotIn("Pause after package active")`; red phase failed with the English fallback. `OverviewCardsTest.test_pause_badge_only_shows_for_an_active_pause` still OK.

### 3. State logic: initial state, `pause_after`, fallback — **PASS**
- **Location:** `nova-project.js:49,55-57,144-156,305`.
- **Evidence:** `pauseActive` starts `false`, initial attributes `aria-pressed=false`/`data-state=inactive`, load sync uses `!!data.pause_after`, response uses boolean `pause_after` with fallback `!pauseActive`. No `innerHTML` usage; `setTx` + `setAttribute` used throughout.

### 4. Complete error handling (stale token, `ok:false`) — **PASS**
- **Location:** `nova-project.js:54`. Guard `if (NV.stale(token) || !result || result.ok === false) return;` leaves state unchanged; `nvpPost` (`nova-project-core.js:368-378`) resolves to `null` on network error, covered by `!result`.

### 5. Minimal solution / architecture conventions — **PASS**
- The change is confined to the view module; no backend, CSS, or new dependency changes. Follows existing `setTx`/`tr`, `nvpButton`, `el` patterns.

### 6. Manifest and delivery record — **PASS**
- Both changed program files have refreshed byte counts/hashes and a GH-320 work-package entry with rationale and test reference. `docs/features/GH-320.md` is a short English delivery record with verification and a link to `F4.md`. No personal home path remains in the doc (verified by grep; the earlier `test_release` failure was correctly diagnosed and fixed).

### 7. Required `full` verification before independent review — **NOT VERIFIED (Medium)**
- **Evidence (supplied, not rerun by me):** `quick` exit 0, `package` exit 0. But `full` run 1 exited 7 (3 baseline modules + `test_release` doc-path defect), `full` run 2 exited 7 (4 baseline modules + `test_output_view_api`). Neither green nor `BASELINE-OK` was reached, contrary to `AGENTS.md` ("Give the reviewer the observed result: green or `BASELINE-OK`"). Focused checks for the two non-baseline reds are green and they are demonstrably unrelated/flaky, but no clean or baseline-accepted full run exists, and the results are absent from `docs/features/GH-320.md`.

### 8. Trillium documentation — **NOT VERIFIED (Medium)**
- **Evidence (my own read-only Trillium search):** no GH-320 page exists in the Features subtree, while sibling packages GH-321, GH-323 and GH-324 each have one. The AGENTS.md requires a German Trillium page describing the realized scope of the work package.

---

## Required fixes

### Medium 1 — Full acceptance evidence incomplete
- **Location:** verification evidence / `docs/features/GH-320.md:30-42`.
- **Consequence:** the documented precondition for independent review (green or `BASELINE-OK`) is unmet; a reviewer cannot treat the unit-suite gate as closed. The flaky `test_output_view_api` failure has no baseline comparison evidence on an unchanged reference state per `docs/verification-baselines.md`.
- **Recommended correction:** record both full runs, the fixed `test_release` defect, and the focused/flaky comparison evidence in the delivery record. If the orchestrator authorizes another full check, obtain a clean `BASELINE-OK`; otherwise explicitly document why the two extra failures are accepted as unrelated. No code change is needed.

### Medium 2 — Required Trillium work-package page missing
- **Location:** Trillium knowledge base, Features subtree.
- **Consequence:** a mandatory documentation target is unfulfilled; handoff evidence is incomplete.
- **Recommended correction:** create a German Trillium page for GH-320 describing the realized scope (toggle, i18n key, button/badge state, verification), consistent with the GH-321/GH-323/GH-324 pages.

---

## Optional suggestion (non-blocking)
- The pause button has no in-flight guard; two very rapid clicks send two identical actions before `pauseActive` updates. The backend operation is idempotent, so impact is low — consider disabling the button while the request is pending for robustness.

---

## Verification limits

- I did not run any tests or verification scripts (read-only review, and per the assignment not to reproduce checks independently). All check outputs are **supplied evidence**, evaluated for consistency with the code and tests I read.
- Shell/Git was unavailable; scope was established from the supplied change-set list plus direct comparison against the scratch baseline. Manifest hashes were not recomputed by me.
- The reported full-run failures were not reproduced; their classification as baseline/flaky relies on the supplied focused results and baseline module list in `tests/verify-baseline.json` (`head_of_vibe` contains the four baseline modules).
- No verification of the previously fixed absolute-home-path was rerun, but grep confirms none remains in `docs/features/GH-320.md`.

The implementation itself is ready; with the two evidence/documentation gaps closed, focused re-review should be sufficient.

Verdict: CHANGES REQUIRED
