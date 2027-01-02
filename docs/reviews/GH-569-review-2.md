# GH-569 focused re-review — round 2

The production blobs are unchanged from round 1 (`vibe_chat.py` `c033ffd`, `vibe_assistant.py` `efd5b23`). Both round-1 minor suggestions are resolved: `tests/unit/test_chat.py:163-168` now names `_signal_leader`/`_stop_confirmed`, and `docs/features/current/support-chat.md:155-158` distinguishes the job leader from `bwrap`.

## Medium — Failed-stop tests still race the monitor/stop owner

**Location:** `tests/unit/test_chat.py:1785-1893`, especially `proc.finish()` followed by finalization or `cancel_job()` at lines 1819, 1853, and 1890-1891.

`ControlledLeader.wait(timeout=None)` waits on `wait_gate` until `finish()` (`tests/unit/test_chat.py:229-233`). Consequently, the monitor normally remains alive during these tests:

- The delayed-exit tests can finalize through `_monitor()` (`src/vibe/vibe_chat.py:1272-1289`) rather than exercising `_watch_failed_stop()` (`src/vibe/vibe_chat.py:963-994`). Thus the round-1 watcher-coverage gap is not deterministically resolved.
- `test_cancel_takes_over_failed_timeout_stop_after_leader_exit` is timing-dependent. After `proc.finish()`, the monitor can finalize `error`/`job.timeout` before the explicit cancel. Additionally, the test can observe `job.stop_failed` while `_run_owned_stop` still has `stop_active=True`; an immediate cancel is then rejected by `_acquire_stop()` and remains `running`. Either interleaving breaks the expected `cancelled` result.

The supplied **95 tests OK / 1 skipped** result is supplied evidence, but does not eliminate these possible schedules.

**Required correction:** Synchronize the test with monitor and stop-owner completion. Use a controlled leader whose un-timed monitor wait has already failed/returned and confirm monitor exit before starting the stop; then exhaust both grace periods and verify watcher finalization. For cancel takeover, ensure neither the monitor nor watcher can win before calling `cancel_job()`. Avoid timing-only synchronization.

The restored persistence-failure case at lines 1895-1949 correctly proves no SIGTERM/SIGKILL, continued `running`/`job.stop_failed`, and replacement rejection.

## Minor documentation evidence to refresh

`docs/features/GH-569.md:67-70` still records **91 tests** and review **PENDING**, despite the supplied 95-test result and existing round-1 review. Refresh this and the manifest’s review-file list/evidence at commit as planned.

The real bwrap test at `tests/unit/test_chat.py:2142-2265` appropriately uses a SIGTERM-ignoring inner child and a lock to detect survival. Its supplied skip has an explicit namespace-probe reason, as the ticket permits. Actual kernel child-namespace cleanup is therefore **NOT VERIFIED in this environment**, but this skip alone is not a blocker.

Verdict: CHANGES REQUIRED
