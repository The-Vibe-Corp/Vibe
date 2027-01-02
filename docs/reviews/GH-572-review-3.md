# GH-572 focused re-review — round 3

## Scope and supplied evidence

Reviewed the complete current uncommitted change set against `57ae45a`, including untracked `docs/features/GH-572.md`; only the eight requested files are present. I inspected the revised stream buffering, queue validation, fail-closed retirement, cancel acquisition, tests, ADR, living docs, record, and manifest.

Supplied results, not rerun by me: six focused tests repeated 3×, 131 chat tests plus 31 assistant-integration tests green, final full run of 4971 tests with 127/127 modules green, and quick/ruff/manifest checks OK. My `git diff --check 57ae45a` was clean.

## Round-2 resolution status

- **Buffered descriptor lines:** Resolved. `_drain_buffer` runs before `select`, preserves complete lines across batch caps, and splits complete lines at EOF before handling the final partial remainder (`src/vibe/vibe_chat.py:1638-1648`, `1692-1757`). The 150-line pause/EOF regression test exercises ordering and exactly-once delivery (`tests/unit/test_chat.py:3164-3275`).
- **Fail-closed retirement:** The round-2 stranded-takeover race is resolved in the inspected paths. Entry state/reason/event are snapshotted, handle retirement and comparison occur under `JOBS_LOCK`, only the entry event is signaled, and `_acquire_stop(report=True)` makes wait-versus-sync atomic (`src/vibe/vibe_chat.py:1760-1841`, `1286-1328`, `2277-2305`). The lifecycle `finally` no longer signals an arbitrary current event. The deterministic unconfirmed-fail-closed/takeover test is present at `tests/unit/test_chat.py:6464-6653`.
- **Queue line validation:** Below/at/above-limit behavior is now implemented using UTF-8 byte length, with descriptor/queue boundary tests and an oversized-job test (`src/vibe/vibe_chat.py:1650-1656`, `1670-1691`; `tests/unit/test_chat.py:3281-3439`). A separate queue-backpressure issue remains below.
- **Failed-retry `stop_reason`:** Resolved. ADR T14/T17 and the invariant distinguish a fresh empty-reason failure from a failed cancel retry restoring an earlier signaled timeout. The test now finishes the leader and verifies T17 `error`/`job.timeout` (`docs/adr/chat-job-lifecycle.md:289-292`, `357-367`; `tests/unit/test_chat.py:2431-2485`).
- **Evidence:** Round-2 red/green evidence and the final 4971-test full run are recorded in `docs/features/GH-572.md:165-203`.

The other ticket contracts remain supported: reduced/listed job fields, single `state` plus `stop_reason`, one lifecycle thread with `Event.wait(timeout)`, central late-event gate, schema-v2 projection, and documented lock order. I found no new lock-order inversion. Cancel/timeout/cancel-during-timeout/natural-exit coverage remains present, and no test-side `time.sleep` dependency greater than one second was found.

## Remaining findings

### 1. Medium — The pump queue still has no backpressure and grows without bound

**Location:** `src/vibe/vibe_chat.py:1625-1636`, `1670-1691`.

The non-descriptor path creates an unbounded `queue.Queue()`, and `_pump` continuously puts every line into it. Draining at most 100 items per lifecycle call does not bound queued memory when a producer outpaces the consumer.

Consumer-side oversized-line handling makes this worse: it sets `self.eof=True`, after which `read_lines()` returns immediately on every later call, but the pump receives no stop signal and continues enqueueing output indefinitely. Thus an oversized line followed by continuous output causes unbounded memory growth rather than merely rejecting the oversized event. This affects non-descriptor production fallback platforms as well as test doubles.

The new tests cover isolated boundary lines, not continuous queue production or oversized-then-continuous output.

**Required correction:** Add bounded-queue backpressure and a coordinated pump-stop/termination protocol for consumer-side error/EOF and job termination. Merely bounding each read batch is insufficient. Add continuous-queue and oversized-then-continuous tests that verify bounded memory behavior and timely timeout/cancel.

### 2. Medium — Fail-closed outcome documentation and ADR transitions do not match the `stopping` path

**Location:** implementation at `src/vibe/vibe_chat.py:1807-1824`; documentation at `docs/adr/chat-job-lifecycle.md:293-294`, `368-380`, `docs/features/GH-572.md:71-75`, `docs/features/current/support-chat.md:307-315`, and `docs/import-manifest.json:16`.

When fail-closed entry state is `stopping` and leader termination is confirmed, the implementation calls `_finish_stop`, producing:

- `cancelled`/`job.cancelled` for cancel, or
- `error`/`job.timeout` for timeout.

It does **not** produce the documented generic `error`/`job.failed` with lifecycle detail. For an unconfirmed entry-`stopping` attempt, it calls `_mark_stop_failed`, following the T12-style path.

In contrast, T18 explicitly includes `stopping → error`/`job.failed`, shows a generic `from_states=("running","stopping","stop_failed")` call, and the ADR invariant, GH-572 record, living docs, and manifest all say confirmed fail-closed stops become `error`/`job.failed`. T10–T12 also do not identify the fail-closed entry-`stopping` code path.

**Required correction:** Distinguish entry `running`/`stop_failed` (generic T18/T19 lifecycle failure) from entry `stopping` (T10/T11/T12 outcome) in the transition table, diagram, invariants, record, living docs, and manifest—or change the implementation if generic `job.failed` was intended. Add a focused exception-during-active-stop test to lock down the intended outcome.

Verdict: CHANGES REQUIRED
