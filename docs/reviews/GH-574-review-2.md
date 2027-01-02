# GH-574 independent review — round 2

## Change set and evidence

Reviewed branch `feature/korbat/gh-574` against starting commit and current HEAD `6433999`. The complete change set was inspected: eight modified files plus untracked `docs/features/GH-574.md` and `docs/reviews/GH-574-review-1.md`. The planned review-2 file is absent as expected and is not a defect.

This was a read-only review; I did not rerun tests. Test results below are **supplied evidence**, not independently reproduced results.

## Round-1 blockers

All three Medium blockers are resolved:

1. **T13 persisted retry ambiguity — resolved.**  
   `src/vibe/vibe_chat.py:1344-1351` now clears `code`, `message`, and `params` before successfully persisting `stopping`; failed acquisition restores the blocking fields through `_stop_failed_fields_locked`. `_job_status` gives `job.stop_failed` precedence only while that code remains, so the cleared retry record derives as `stopping`.  
   `test_cancel_takes_over_failed_timeout_stop_and_changes_reason_to_cancel` independently reads the persisted record and asserts its cleared fields and derived `status="stopping"` (`tests/unit/test_chat.py:935-953`). Existing T5/T14 persistence-failure coverage remains, while T12 and T15 behavior is unchanged. The ADR state table, T4/T5/T13/T14 rows, and living documentation consistently describe the new representation.

2. **Saved-open boot extra session GET — resolved.**  
   The boot callback applies the boot response, calls `chatSetState('open')`, and refreshes questions without calling `chatLoad()` (`bin/web/nova-chat.js:1443-1453`). `chatSetState` still starts the active polling timer, so running/stopping restoration remains functional.  
   `test_saved_open_terminal_and_stop_failed_sessions_load_once_on_boot` counts session requests across reload and a three-second settling period for both terminal and `stop_failed` jobs, asserting exactly one boot GET (`tests/browser/test_chat_ui.py:1847-1897`).

3. **Unknown/empty state contract — resolved.**  
   Backend `_job_status` normalizes empty, missing, and unknown raw states to public `status="error"` while `_public` retains the compatibility `state` projection (`src/vibe/vibe_chat.py:480-499,646-670`). Frontend `chatJobStatus` accepts only the six defined statuses and applies equivalent fallback derivation, including `error` for an existing job with empty/unknown state (`bin/web/nova-chat.js:371-392`).  
   Unit and browser tests cover server normalization, localized error fallback, hidden cancel, enabled send, and older payloads without `status`. ADR, support-chat documentation, and the feature record agree with this contract.

The optional evidence-chronology suggestion is also addressed: `docs/features/GH-574.md:100-115` and the manifest entry distinguish the initial 5005-test full run, round-1 fixes, final 5006-test authorized rerun, and post-documentation focused checks.

## Acceptance criteria and regression check

- **Per-state UI text and buttons:** Supported by the six branches in `chatSyncRunning` and browser tests at `tests/browser/test_chat_ui.py:1289-1571`, including localized text, `data-state`, send availability, cancel visibility, and `stop_failed` retry behavior.
- **Removed excluded UI scenarios:** No background/late-reply identifiers or texts remain under `bin`; replacement browser tests assert their absence and the inverse polling behavior.
- **Active polling and one completion refresh:** Session GETs are gated to `running`/`stopping`; the sequence-guarded active-to-non-active branch initiates one nested completion request (`bin/web/nova-chat.js:792-855`). Running, stopping, terminal, `stop_failed`, and saved-open request-count tests exercise the contract.
- **T4/T5/T12/T13/T14/T15 semantics:** No contradictory derivation or documentation remains. Existing failure/finalization assertions were retained, and the new retry assertions strengthen rather than weaken coverage.
- **Schema and ordinary status derivation:** The persisted schema is unchanged; `status` is additive and terminal errors with preserved `stop_reason` remain `error`.

## Supplied validation

- Round-1 red regression evidence: 2 unit tests/4 failures and 3 browser tests/8 failures before fixes.
- After fixes: 162 unit tests OK with 1 skip; 17 focused browser methods OK; complete browser chat suite 45 tests OK.
- Authorized `verify.sh full`: exit 0, 5006 tests, 128/128 modules, 0 failed, without baseline reliance.
- Import manifest: 143 files OK; post-documentation focused documentation/import/code-quality run: 30 tests OK; final `verify.sh quick`: exit 0.

Tester ownership, red-run chronology, and authorization chronology remain supplied attestations rather than independently reproducible repository evidence; no material acceptance-evidence gap results.

No remaining Critical, High, or Medium findings. No optional suggestions.

Verdict: PASS
