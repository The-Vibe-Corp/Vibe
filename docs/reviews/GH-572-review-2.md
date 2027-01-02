# GH-572 focused re-review — round 2

## Scope and evidence

Reviewed the complete current uncommitted change set against `57ae45a`, including untracked `docs/features/GH-572.md`; the worktree contains exactly the eight requested files. I inspected the revised lifecycle, stream batching, stop-attempt coordination, fail-closed paths, tests, ADR, living documentation, record, and manifest.

The reported 9 focused tests repeated 3×, 126 chat tests plus 31 assistant-integration tests, and final full run of 4966 tests with 127/127 modules green are **supplied results**; I did not rerun tests. `git diff --check 57ae45a` was clean.

## Round-1 resolution status

1. **Bounded stream reads:** Partially resolved. Descriptor/queue batch caps and continuous-output tests exist, but findings 1 and 3 below remain.
2. **Stale `stop_done`:** The normal `_run_owned_stop` path now uses a fresh captured event and has a deterministic regression test. The new fail-closed path reintroduces the same problem, detailed in finding 2.
3. **Lifecycle start/exception handling:** Creation/start wrappers, exception handling, handle cleanup, and focused tests were added. An unconfirmed-fail-closed/cancel race remains in finding 2.
4. **Removed `await_exit`:** The boolean is gone and delayed finalization now uses `stop_reason`. Code and fresh-persistence-failure tests are present; documentation is inconsistent for failed retries, as detailed in finding 4.
5. **ADR transitions:** T16/T17 now cover direct delayed `stop_failed` terminal transitions, and T18/T19 plus diagram/mapping entries cover fail-closed handling. The earlier missing-transition blocker is resolved, subject to the new accuracy issues below.
6. **Evidence and minors:** Red-run evidence and final full results are now recorded in `docs/features/GH-572.md:125-156`. The thread-count test now records thread creation deterministically, and the record includes the final full run. These round-1 items are resolved.

No new lock-order inversion was found in the added paths: `_fail_closed_lifecycle` releases `JOBS_LOCK` around `_stop_confirmed`, and its finish/persist paths retain `JOBS_LOCK → STORE_LOCK`. The central late-event gate and schema-v2 projection are unchanged.

## Findings

### 1. High — Batch limits can strand and coalesce valid buffered lines

**Location:** `src/vibe/vibe_chat.py:1664-1670`, `1681-1688`, `1692-1701`.

When the 100-line batch limit is reached inside the newline loop, `read_lines()` returns with additional **complete** lines still in `self.buffer`. On the next call, `select` runs before those buffered lines are drained. If the pipe is temporarily empty, the function returns without processing them.

At EOF, the remaining buffer is appended as one line without splitting its embedded newlines. For example, 150 small JSON lines read in one chunk leave 50 complete lines buffered after the first batch; at EOF those 50 lines can be coalesced into one invalid JSON value and discarded by `event_parts`. This can lose assistant text, session capture, progress, and audit events or delay them indefinitely until more output arrives.

The continuous-output tests use unterminated one-byte reads and do not exercise this boundary.

**Required correction:** Drain already-buffered complete lines before waiting for new descriptor data, and split all complete lines at EOF before handling only the final partial line. Add a test with more than 100 small lines in one chunk followed by a pause and EOF, asserting every event is processed exactly once and in order.

### 2. High — Fail-closed exit can notify a newer cancel and leave `stopping` with no lifecycle thread

**Location:** `src/vibe/vibe_chat.py:1721-1755`, `1773-1778`, `1312-1318`, `2205-2222`.

The normal stop path is attempt-specific, but `_fail_closed_lifecycle` and the `_lifecycle` `finally` block look up `job["stop_done"]` at notification time rather than retaining the old attempt’s event.

A concrete unconfirmed-failure interleaving is:

1. `_fail_closed_lifecycle` marks the job `stop_failed` at lines 1747-1751, but the old lifecycle handle remains installed until the `finally` block.
2. A new cancel takes over, changes the job to `stopping`, and installs a fresh event at lines 1312-1318.
3. The cancel captures the still-non-`None` old handle and waits at lines 2214-2222.
4. The old fail-closed path or its `finally` reads and sets the **new** event, then clears the handle.
5. The cancel wakes, but no lifecycle thread remains to execute its acquired stop. The job can remain `stopping` indefinitely; subsequent cancel calls return early at lines 2209-2211 because they only acquire from `running` or `stop_failed`.

Additionally, the previously captured `previous_reason` at line 1729 can overwrite a newer cancel reason at line 1749. This contradicts the ADR/record claims that an old attempt can never notify a newer one.

**Required correction:** Make fail-closed retirement attempt-aware: retain the old event, use expected state/reason compare-and-set, and coordinate handle retirement and notification so a new acquisition cannot be stranded. Add a deterministic unconfirmed-fail-closed versus cancel-takeover test; current lifecycle-exception coverage only exercises confirmed termination.

### 3. Medium — The 4 MiB line limit is not enforced on the queue path

**Location:** `src/vibe/vibe_chat.py:1641-1654` versus descriptor checks at `1683-1705`; claims in `docs/features/current/support-chat.md:297-301` and `docs/import-manifest.json:16`.

The queue branch appends every queued line without checking its size. `STREAM_MAX_LINE_BYTES` is enforced only for descriptor input. Non-descriptor iterators, including the Windows production fallback, therefore bypass the documented 4 MiB limit and pass oversized lines into JSON/event processing. No line-limit tests were found for either branch.

**Required correction:** Apply equivalent byte-length validation and stream-error/EOF handling to queued lines, and add descriptor and queue boundary tests immediately below, at, and above the limit.

### 4. Medium — Failed-retry `stop_reason` documentation contradicts the implementation

**Location:** `docs/adr/chat-job-lifecycle.md:357-365`, `docs/features/GH-572.md:60-66`, `docs/features/current/support-chat.md:729-740`; code at `src/vibe/vibe_chat.py:1312-1317`, `1802-1805`.

The ADR says that after a pre-signal persistence failure restores the previous reason, “such a `stop_failed` state never auto-finalizes.” The record and living-document history make the same unqualified claim.

However, a failed retry restores a previous non-empty reason, and the lifecycle finalizes every `stop_failed` with a non-empty reason after confirmed leader exit. Thus a failed cancel retry of an earlier signaled timeout can still finalize automatically as `job.timeout` under T17. Only a fresh failure restoring `""` is necessarily barred from delayed finalization.

**Required correction:** Clarify that a fresh pre-signal failure with restored empty reason never auto-finalizes, while a failed retry preserves the earlier signaled attempt and may finalize under that earlier reason—or change the code if that was not intended. Add a failed-retry-then-leader-exit test and align the ADR, record, living docs, and manifest wording.

Verdict: CHANGES REQUIRED
