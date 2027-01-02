# GH-569 focused re-review — round 3

Production remains unchanged. The round-1 minor suggestions and the round-2 documentation issue are resolved. `docs/features/GH-569.md:67-72` now records 95 tests and reviews 1/2, with round 3 appropriately pending.

## Medium — Cancel-takeover test still has a watcher race

**Location:** `tests/unit/test_chat.py:1913-1934`, especially lines 1931-1932.

The new helper deterministically confirms monitor exit, and `wait_local_job_condition()` correctly waits under `JOBS_LOCK` for `job.stop_failed` with `stop_active is False`. Therefore the two delayed-exit tests now leave only `_watch_failed_stop()` able to finalize after `proc.finish()`; that part of the round-2 finding is resolved.

The takeover test still relies on `STOP_WATCH_SETTLE = 2.0` to keep the watcher from winning. This does not establish a happens-before relationship:

1. The test reports leader exit at line 1931.
2. The watcher can finish its settle sleep and observe that exit through `_process_exited()` (`src/vibe/vibe_chat.py:979`).
3. It can finalize `error`/`job.timeout` at line 989 before the test thread enters `cancel_job()` at line 1932.
4. The test then receives `job.timeout` instead of the expected `cancelled`/`job.cancelled`.

The two-second settle and four supplied green runs reduce likelihood but do not remove the race; once awake, the watcher also polls every 0.1 seconds. This remains timing-only synchronization, contrary to the round-2 required correction.

**Required correction:** Gate `_watch_failed_stop` with a test-controlled `threading.Event`: let the watcher start, hold it before its polling loop, report leader exit and complete synchronous `cancel_job()`, then release the watcher so it observes the terminal state. Retain the new monitor-exit and `stop_active` synchronization. No production change is indicated.

The persistence-failure test remains valid, and the real bwrap cleanup case remains permissibly skipped/**NOT VERIFIED** in this environment. Supplied validation is four focused runs of **95 OK / 1 skipped**; no tests were rerun by this reviewer.

Verdict: CHANGES REQUIRED
