# Review — GH-547 (round 2)

**Change set reviewed:** current working tree against `7f3a519`, focusing on the delta from round 1: three unit-test modules, updated documentation/manifest, and the added round-1 review. The complete status now shows nine modified files and two untracked files; there is no scope gap. I did not run tests. Read-only `git diff --check 7f3a519` is clean. Test results below are **supplied evidence**.

## Round-1 follow-up

- The supplied final unflagged `verify.sh full` exited 0 with 4772 tests and 126/126 modules passing; the focused run passed 201 tests with two skips, and final `quick` exited 0. This would resolve the previous gate-result blocker if obtained without weakening the checks.
- The inaccurate combined setup/cleanup explanation from round 1 was removed. However, its removal is premature for the cleanup failure for the reason below.
- No further Home production changes were introduced, so the previously supported rendering, guide, dismissal, first-run, and stale-token criteria are unchanged.

## Blocker

### Medium — Cleanup failures are suppressed rather than resolved

**Locations:**  
- `tests/unit/test_output_view_api.py:166,1072,2620`  
- `tests/unit/test_project_guide.py:1361`  
- Related claims at `docs/features/GH-547.md:35-41,51` and the removal in `docs/known-issues.md`

**Impact:** Fixtures that previously used strict `TemporaryDirectory()` cleanup now use `ignore_cleanup_errors=True`. In `test_output_view_api.py`, this directly suppresses the `ENOTEMPTY` teardown failure that caused the round-1 full-gate failure. No new server/thread quiescence or cleanup synchronization was added—the described teardown ordering already existed. Consequently, the green full run can coexist with the same cleanup race or persistent cleanup failure, potentially leaving temporary artifacts behind. Changing these fixtures after the red gate therefore weakens a valid failure signal instead of demonstrating resolution, contrary to the project's prohibition on weakening checks to obtain a pass. The documentation’s description of this as resolved “fixture hardening” is correspondingly unsupported.

**Required correction:** Restore strict cleanup and fix the fixture lifecycle: stop and join all relevant servers, request threads, and child processes before removal, or use a bounded retry for transient `ENOTEMPTY` that still surfaces persistent errors. Keep the known issue recorded until strict focused runs and an authorized unflagged full run pass. Then update the delivery record to describe the actual correction.

## Optional suggestion

### Minor — Scope the longer HTTP timeouts to slow probes

**Locations:** `tests/unit/test_setup.py:1148` and `tests/unit/test_project_guide.py:1470`.

These shared helpers now apply 60 seconds to every request, not only the known-slow `/api/setup` calls. Consider a per-request timeout so unrelated endpoint hangs retain the original detection time. The timeout changes still fail on expiry and do not remove assertions; this is separate from the blocking cleanup suppression.

Verdict: CHANGES REQUIRED
