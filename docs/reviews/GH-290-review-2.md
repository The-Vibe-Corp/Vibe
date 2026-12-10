# Focused re-review 2 — GH-290

Scope inspected: the final `updateRun()` (`bin/web/nova-setup.js:1121-1131`), `refresh()` (`:1210-1216`), the load/error paths in `loadOpenCode()`/`openCodePost()` (`:937-998`), the new browser case `test_run_button_on_default_setup_tab_requires_opencode_access` (`tests/browser/test_setup_ui.py:913-976`), and the refreshed import-manifest entry. No other files changed in this round beyond the saved `docs/reviews/GH-290-review-1.md`.

## Resolution of the remaining High finding

- **Fail-closed gate:** `ready = stepDone && !opencodeError && !!opencode && (state === 'F' || state === 'C')`. There is no probe-only fallback; null state, load error, A/B/D/E/X all leave `run.disabled = true` and the step-2 hint visible. C still permits continuing, as required.
- **Every entry path:** `refresh()` now unconditionally runs `Promise.all([syncOnce(), loadOpenCode()])`, so the default `#/setup` (systemcheck) tab loads the OpenCode state too. The previous permissive path is gone.
- **Error behavior:** `loadOpenCode()` sets `opencodeError` on failure and calls `updateRun()` in `finally`; early `NV.stale`/403 returns leave `opencode` null, which is also fail-closed. `openCodePost()` updates `updateRun()` on success and on error responses carrying state.

## Test evidence

The new browser case genuinely exercises the defect: it opens bare `#/setup`, asserts the selected tab is `systemcheck`, verifies an unrequested `GET /api/setup/opencode` returned state D, and checks run-disabled + hint-visible without ever selecting the OpenCode tab; it then establishes access and a model via the API, reopens bare `#/setup`, and checks state F with run-enabled + hint-hidden. Assertions are strong and no existing expectation was weakened. Supplied result: 17 browser tests OK; `node --check` OK; import-manifest OK (116 files). The reviewer did not re-run checks; direct hashing was blocked by tool permission, and the manifest value was inspected in the file.

## Remaining issues

No Critical, High, or Medium findings remain from the original review. The two previously listed minor items (composed end-to-end integration test; state-C wording versus GH-224) were explicitly optional and remain non-blocking; the F26/GH-224 conflict stays documented in `docs/features/GH-290.md` and the Trilium note. No new regressions were introduced by the round-2 changes.

Verification limits: check results are coordinator-supplied, not re-executed by the reviewer; the complete uncommitted change set was inspected read-only, including untracked new files.

Verdict: PASS
