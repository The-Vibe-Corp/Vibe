# GH-572 independent review — round 1

## Change set and supplied evidence

Reviewed the complete uncommitted change set against starting commit `57ae45a`: the seven modified files shown by `git status` plus the untracked `docs/features/GH-572.md`. No additional worktree changes were present. I also read the ticket, SPEC, project rules, lifecycle ADR, living documentation, verification scripts, implementation, and relevant tests.

The following results are **supplied evidence**, not tests I reran:

- Focused chat/integration suites: 150 tests OK, 6 skipped.
- Documentation/manifest/quality/modularization suites: 38 tests OK.
- Import-manifest check: OK, 143 files.
- `verify.sh quick`: exit 0.
- Final `verify.sh full`: exit 0, 4959 tests, 127/127 modules green.
- Ruff check/format check: OK.

My permitted `git diff --check 57ae45a` was clean.

## Supported criteria

- **Field count and schema projection:** The job-dict status-field count is reduced from `ec77a7d`, and the current job-dict keys are covered by the ADR’s schema and process-local-field lists. `_job_record` and `_public` project both `stopping` and `stop_failed` to `running`; the schema-v2 field set remains unchanged (`src/vibe/vibe_chat.py:500-545`, `618-638`, `1958-1983`). The separate single-logical-state issue is below.
- **Late-event gate:** Production text, session, progress, tool/error audit handling goes through `_event_gate`; the state check and handler execute under `JOBS_LOCK` (`src/vibe/vibe_chat.py:1327-1396`, `1681-1682`). I found no second production side-effect path for these stream events.
- **Lock order:** The module-head order is present at `src/vibe/vibe_chat.py:45-50`. I traced nested acquisition through start, spawn, `JOBS_LOCK`, `STORE_LOCK`, job/session file locks, orphan reconciliation, stop/orphan helpers, and event handlers. I found no path that acquires an earlier lock while holding a later one.
- **Existing test expectations:** Cancel, timeout, cancel-during-timeout-stop, and natural-exit cases remain present. The diff strengthens several `running`/`stop_failed` assertions rather than weakening them. No test-side `time.sleep` greater than one second was found; long sleeps are inside child fixtures, not test synchronization waits. Race-freedom is not fully supported because of the findings below.

## Blockers

### 1. High — Continuous output can prevent both timeout and cancel from executing

**Location:** `src/vibe/vibe_chat.py:1619-1664`, with the lifecycle checks at `1681-1709` and cancel wait at `2097-2107`.

Both `read_lines()` loops are unbounded. The descriptor branch reads until `select` reports no data, and the queue branch drains until `queue.Empty`. A child that keeps the pipe readable, or a pump that keeps the queue nonempty, can therefore keep the sole lifecycle thread inside `read_lines()` indefinitely.

Consequences:

- The deadline check is never reached, so the total timeout is not enforced.
- `cancel_job` can record `stopping`, but then waits on `stop_done`; only the stuck lifecycle thread can execute `_run_owned_stop` and set that event.
- This is a regression from the former independent watchdog/synchronous cancel paths.

**Required correction:** Bound each read/drain batch by bytes, chunks, or items and return to the lifecycle loop so it can recheck stop state and the deadline between batches. Add a deterministic continuously-ready descriptor/queue test proving that timeout and cancel still execute.

### 2. Medium — A previous failed attempt can release a retry’s `stop_done` wait prematurely

**Location:** `src/vibe/vibe_chat.py:1295-1302`, `1690-1697`, `2097-2107`.

A concrete interleaving is:

1. The old stop fails and `_run_owned_stop` returns after exposing `stop_failed`.
2. Before the old lifecycle executes `stop_done.set()` at line 1697, cancel takes over, changes the job to `stopping`, and clears `stop_done` at line 1302.
3. The old lifecycle then sets the same event.
4. The retrying cancel wakes and returns while the new stop is still running.

The returned public view can consequently still be `running`/`job.stop_failed`, and the takeover test at `tests/unit/test_chat.py:2159-2231` has an uncontrolled race window.

**Required correction:** Make completion notification attempt-specific, or serialize failure notification with the state transition so an older attempt cannot set a newer attempt’s event. Add a deterministic retry-interleaving test.

### 3. Medium — A non-`None` lifecycle handle can leave cancel waiting forever

**Location:** `src/vibe/vibe_chat.py:2035-2065`, `1666-1743`, `2099-2107`.

The handle is assigned before `thread.start()`, and `cancel_job` treats every non-`None` handle as proof that somebody will set `stop_done`. If `thread.start()` fails, or the lifecycle exits through an uncaught exception before its normal notification paths, the handle remains non-`None` and cancel waits indefinitely. The synchronous fallback only handles `lifecycle is None`.

This also contradicts the record’s wording that the handle is set when the thread starts.

**Required correction:** Handle thread-start failure and unexpected lifecycle termination explicitly. Track started/finished state safely and provide a synchronous retry path or another guaranteed completion mechanism; cover start failure and exceptional lifecycle exit with focused tests.

### 4. Medium — `await_exit` is a second, undocumented stop-coordination boolean

**Location:** `src/vibe/vibe_chat.py:1679`, `1695-1701`; `docs/adr/chat-job-lifecycle.md:220-238`.

`await_exit` determines whether a `stop_failed` job may finalize after a later leader exit. A persistence failure in `_acquire_stop` leaves it false, while an executed but unconfirmed stop sets it true. Thus two jobs with the same documented `state`, `stop_reason`, `code`, and `params` can follow different terminal behavior solely because of this extra boolean.

That conflicts with the single-logical-state/no-extra-stop-booleans criterion and with the ADR’s statement that stop state is derived from `stop_reason` and `code`/`params`. The boolean is not listed in the ADR.

**Required correction:** Remove this separate mode or represent the distinction in the documented logical state/projection, then align the ADR and tests.

### 5. Medium — The ADR omits implemented `stop_failed` terminal transitions

**Location:** `docs/adr/chat-job-lifecycle.md:272-275`, `281-299`; implementation at `src/vibe/vibe_chat.py:1221-1246`, `1699-1703`.

With `delayed=True`, `_finish_stop` explicitly requires `expected_state="stop_failed"` and can transition directly to:

- `stop_failed → cancelled` for cancel, or
- `stop_failed → error`/`job.timeout` for timeout.

T10/T11 and the diagram only permit those terminal transitions from `stopping`. T13 is documented as `stop_failed → stopping`, but its prose also mentions delayed finalization without representing the actual source, destination, or persisted result. The ADR therefore does not satisfy the requirement that its transitions match the code.

**Required correction:** Add the direct delayed-exit transitions to the table and diagram, or change the implementation to pass through a documented `stopping` transition first. Update the invariant/mutation mapping accordingly.

### 6. Medium — Test-first compliance is NOT VERIFIED

**Location:** `docs/features/GH-572.md:82-92` and the supplied verification evidence.

The project requires a relevant pre-fix failing run for changed testable behavior, followed by the green run. Only final green results are supplied; no pre-fix red-run evidence is recorded or included.

**Required correction:** Supply the tester’s existing red/green evidence for the changed cases. Do not manufacture a new red run after the fact.

## Minor suggestions

- **Test robustness:** `tests/unit/test_chat.py:2645-2702` counts global live threads with `threading.enumerate()`. This can include unrelated threads and only observes the descriptor-less pump after it has already exited. Prefer the job’s lifecycle handle or instrument thread creation for a deterministic assertion.
- **Record completeness:** When revising the package, add the supplied final full-run result to `docs/features/GH-572.md:82-92`; the record currently stops at `quick` and says the full run is still to be assigned.

Verdict: CHANGES REQUIRED
