# GH-568 focused re-review — round 2

## Change set

Re-reviewed the worktree against starting commit `0bc62d0` and the saved round-1 report. Git status now shows the original five documentation paths plus the expected new `docs/reviews/GH-568-review-1.md`. The ADR contains the round-1 corrections. No code or test files are modified.

The delivery record and manifest still point to review 1; updating them with the saved round-2 report after this review is expected post-review completion, not a finding.

## Round-1 findings

- **Medium blocker — resolved.** T9/T15 at `docs/adr/chat-job-lifecycle.md:200,206` now distinguish an accepted durable write from the rejected-write fallback. The invariant at lines 274-284 accurately describes `_reconcile_orphan`: it re-reads and returns a readable current record, or returns the reconciled `error` record for that read only when the re-read yields `None`. This matches `src/vibe/vibe_chat.py:758-761` and its use through `_effective_job` at lines 781-798. The “every state change maps to a table row” criterion is now supported.
- **Minor suggestion — resolved.** The nested `progress` behavior at ADR line 320 now matches `_progress_value` at `src/vibe/vibe_chat.py:433-443`: invalid/missing tool yields `null`, while a valid tool with missing/invalid `at` yields `at: 0.0`.

## Updated text checked

- The signal-scoping clarification at ADR lines 259-267 matches the persistence gates in `_acquire_stop`, `sync_tracker`, and `_stop_confirmed` (`vibe_chat.py:1567-1593,1703-1787`). The separate initial-persistence and rejected-start cleanup paths at lines 2507-2533 correctly remain exceptions for freshly spawned processes.
- The terminal-persistence invariant at lines 268-273 matches `_finish`: the local job object is mutated before the ignored best-effort persistence result (`vibe_chat.py:1617-1628`). Effective lookup continues to apply the separately documented generation/`ended` rules at lines 764-778.
- No new Critical, High, or Medium finding resulted from these edits.

## Optional suggestion

- **Minor:** ADR lines 268-273 could say “the local `JOBS` object remains terminal” instead of “the owning process still reports the terminal state locally.” A newer persisted generation can still win the effective `job_view` lookup. The following effective-lookup documentation already states that rule, so this is a wording clarification, not a blocker.

## Supplied verification

Not independently rerun:

- The green full run—exit 0, 4974 tests, 127/127 modules—was supplied from before the latest ADR-only corrections.
- After those corrections, the supplied current results are `check-import-manifest.py` exit 0 with 143 files, `verify.sh quick` exit 0, and 41 focused tests OK with one skip.
- The tester’s renewed cross-check of reconciliation, terminal persistence, stop signalling, and progress normalization is supplied evidence; I independently inspected the corresponding code paths above.

These checks are adequate for the narrow documentation-only corrections. No test changes were made or needed.

Verdict: PASS
