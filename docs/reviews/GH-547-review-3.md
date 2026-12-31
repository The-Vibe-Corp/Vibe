# Review — GH-547 (round 3)

**Change set reviewed:** current working tree against `7f3a519`, focusing on the delta from round 2 in `tests/unit/test_output_view_api.py`, `tests/unit/test_project_guide.py`, `tests/unit/test_setup.py`, and the associated documentation/manifest. The added round-2 review was also inspected. There is no change-set scope gap. I did not run tests; all test results below are **supplied evidence**. Read-only `git diff --check 7f3a519` is clean.

## Round-2 blocker — Resolved

- **Strict cleanup restored:** all six fixtures in `test_output_view_api.py` now use strict `tempfile.TemporaryDirectory()`, and `test_project_guide.py` no longer contains `ignore_cleanup_errors=True`.
- **Cleanup remains fail-fast where appropriate:** `_cleanup_temp_dir` at `tests/unit/test_output_view_api.py:74-88` retries at most five times and only for `errno.ENOTEMPTY`. Persistent `ENOTEMPTY` and every other `OSError` are re-raised. All six class teardowns call this helper only after their process/server shutdown steps.
- **Handler lifecycle addressed:** all eight `ThreadingHTTPServer` constructions now set `daemon_threads = False`, allowing `server_close()` to join active request handlers before temporary-directory removal. `B14ApiFixture.tearDown()` at lines 3805-3806 also stops per-test private run servers, with `stop_run_servers()` performing shutdown, `server_close()`, thread join, and credential removal.
- **Timeouts scoped:** `tests/unit/test_setup.py:1148-1149` and `tests/unit/test_project_guide.py:1469-1471` retain 10 seconds for ordinary paths and use 60 seconds only for paths beginning `/api/setup`.
- No test assertions or expected behavioral results were weakened.

The supplied strict-lifecycle verification is adequate: 201 focused tests passed with two skips, the authorized unflagged full run exited 0 with 4772 tests and 126/126 modules passing, and final `quick` exited 0. This resolves both the round-2 blocker and the earlier full-gate evidence gap. No new Critical, High, or Medium issue was found; the previously reviewed Home implementation is unchanged.

## Optional suggestion

### Minor — Complete the review paths in the manifest entry

**Location:** `docs/import-manifest.json:5-17`.

The GH-547 work-package entry lists `docs/reviews/GH-547-review-1.md` but not the newly added `GH-547-review-2.md`. When the coordinator saves this round’s report, consider adding the round-2 and round-3 review paths and rerunning `quick` after that final manifest edit.

Verdict: PASS
