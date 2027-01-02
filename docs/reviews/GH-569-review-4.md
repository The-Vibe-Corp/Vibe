# GH-569 focused re-review — round 4

The round-3 Medium is resolved. In `tests/unit/test_chat.py:1915-1964`:

- `held_watcher` signals `watcher_started` before blocking on `watcher_release`.
- The test confirms the monitor has exited, the failed stop is inactive, and the watcher is held before calling `proc.finish(0)` and synchronous `cancel_job()`.
- Cancellation therefore completes while the watcher cannot compete.
- The `finally` block releases and joins the watcher; the final assertions confirm it observes and preserves `cancelled`/`job.cancelled`.

This replaces timing-based synchronization with explicit event ordering. The confirmed-monitor-exit helper, `stop_active` synchronization, two delayed-exit watcher tests, and persistence-failure test remain intact. Production files are unchanged, and no new Critical, High, Medium, or Minor issue was found in the test-only delta.

Supplied validation: three focused runs, each **95 tests OK / 1 skipped** with the explicit bwrap namespace-probe skip. Not rerun by this reviewer.

Verdict: PASS
