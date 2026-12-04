# Review Report — GH-179 (Packages cannot be run successively in one session)

**Reviewer:** Independent tester (read-only). **Change set:** all uncommitted changes in worktree `vibe-GH-179-_78gxkd2` against start commit `bb6040f`: `bin/vibe_runner.py` (diff inspected), `tests/unit/test_session_continue.py` (current state + baseline copy compared), `docs/import-manifest.json` (GH-179 entry + `bin/vibe_runner.py` files entry), and untracked `docs/features/GH-179.md` (read in full). Scope was fully established; the integration checkout was not touched.

**Evidence note:** Shell/Git commands were denied by permissions after the first calls (I could not re-run tests or recompute hashes myself; this matches the precedent recorded in `docs/reviews/AP17-review-1.md`). All test/verify results below are **supplied** evidence; I verified their plausibility directly from source instead.

## Criteria assessment

**Fix stops the reported failure loop — satisfied.** The runtime log (`/var/log/custom/vibe-dev/vibe.log:5391-5445`, independently read) confirms the bug exactly: `VIBE_RESUME_PACKAGE=GH-173` was exported (the "nicht mehr offen" hint appears), yet the old code applied the session to GH-174..GH-177; GH-174 burned 6/6 attempts on the deleted worktree `vibe-GH-173-ugvge_kz`, with retries retaining the doomed session because no session event was captured. The new logic (`bin/vibe_runner.py:2667-2680`) addresses both layers: (a) `ID == RESUME_PACKAGE` prevents application when the resume package is closed (this alone fixes the logged scenario), and (b) the `realpath(RESUME_WORKTREE) != realpath(WT)` guard covers the case where the resume package *is* selected but its worktree path changed. `WT` is correctly assigned by `create_worktree()` (line 2563) before the guard runs. `_load_settings` runs once per process (line 3050), so `CONTINUE_PENDING` is seeded once; `_run_package_loop` is called once (line 3115). No other code path consumes `VIBE_CONTINUE_SESSION` for resumption (`RESUME_SESSION` is only used at lines 1198-1199).

**No weakening of F25 retries, plain runs, invalid ids, Pi — satisfied.** Retry logic (lines 2997-3012) is untouched and the new test `test_retry_after_a_continued_attempt_uses_the_attempt_session` pins it together with the fresh next package. `RunnerPlainRepeatTest`, `RunnerPiNeverContinuesTest`, and the F25/Pi suites are unchanged (verified against the baseline copy). Pi never receives `--session` (lines 1175-1201); invalid ids are still blanked by regex at load (lines 2219-2224), and `CONTINUE_PENDING` inherits the validated value (order verified at lines 2219-2226).

**Tests are meaningful and independent — satisfied.** All five `RunnerContinueChainTest` cases fail on the old code for the intended reason (old code passed `--session` to every package): the first-package test (records[1] would carry `--session` and two "Fortsetzung" lines), named-resume (unselected package would carry it), not-selected (`AP14-9`, both would carry it), vanished worktree (both would carry it), and retry-chain (records[2] would carry it). Assertions check the real opencode argv via `opencode_arg_records` (NUL-separated per call), not log echoes; the `assertNotIn("--session", record)` list-membership check is sound. Claimed red (5 failures) / green (27 OK) is consistent — I independently count 27 test methods in the module.

**Edge cases checked:** selection order with a named resume package (test is order-robust; `--prefer` semantics at `vibe_runner.py:929`); resume package never selected (`CONTINUE_PENDING` stays set, run ends harmlessly, end-of-run sandbox removal still keyed on `CONTINUE_SESSION` at line 3179); empty `VIBE_RESUME_WORKTREE` (guard skipped — see Minor 1); completed-run reuse (guard trips or resume package is closed); RECONNECT to the same registered worktree resumes correctly (realpath equality); quota path consumes the continuation at most once, matching "applied at most once".

**Manifest and documentation — satisfied.** `check-import-manifest.py:121-129` recomputes bytes/SHA-256, and `VERIFY_QUICK` (`.vibe/project.env:4`) runs it, so the supplied quick exit 0 supports manifest accuracy. `docs/features/GH-179.md` is accurate and proportional (including the sessions-resume limitation, which I verified: `vibe_runs.py:1487-1513` clears ticket sessions on package finish; `finish_closed_package` calls it at `vibe_runner.py:1987-2007`).

## Blockers

None.

## Minor / suggestions (non-blocking)

1. **Minor (suggestion):** With an empty `VIBE_RESUME_WORKTREE` (integration-bound session, no register hint), the guard is skipped and the first package may still attempt an unresumable session and burn its retries (`vibe_runner.py:2673` requires a non-empty hint). Bounded to one package (loop fixed); consider skipping continuation when the hint is absent, if opencode semantics confirm the mismatch.
2. **Minor (suggestion):** The residual `sessions-resume` path (`vibe_runner.py:2681-2695`, `vibe_tickets.py:369-376`) applies a stored session without worktree validation; external worktree deletion between runs could burn one package's retries. Correctly out of scope, documented in the delivery record; the same realpath guard against the worktree register would be a cheap future hardening.
3. **Minor (suggestion):** `cleanup_worktree()` still keys `--keep-sandbox-state` on the run-wide `CONTINUE_SESSION` (line 1546), so packages after the continuation is consumed retain state unnecessarily — unchanged pre-existing behavior, bounded by end-of-run removal; no action required for this ticket.

## Verdict

Complete change set inspected, all acceptance-relevant behavior supported by implementation plus consistent supplied test evidence; no Critical, High, or Medium findings.

Verdict: PASS
