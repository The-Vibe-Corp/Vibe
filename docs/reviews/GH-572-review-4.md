# GH-572 focused re-review — round 4

## Scope and supplied evidence

Reviewed the complete current uncommitted change set against `57ae45a`, including untracked `docs/features/GH-572.md`; only the eight requested files are present.

Supplied results, not rerun by me: four focused tests repeated 3×, 135 chat tests plus 31 assistant-integration tests green, final full run of 4975 tests with 127/127 modules green, and quick/ruff/manifest checks OK. My `git diff --check 57ae45a` was clean.

## Round-3 resolution status

- **Bounded pump queue:** The reported unbounded `Queue` growth is addressed with `STREAM_QUEUE_MAX=100`, `queue.Queue(maxsize=...)`, timed puts, a stop event, lazy pump startup, and stream closure in lifecycle `finally` (`src/vibe/vibe_chat.py:1610-1667`, `1895-1958`). Continuous timeout/cancel and oversized-then-continuous tests are present at `tests/unit/test_chat.py:3468-3873`. A new line-validation regression is described below.
- **Fail-closed entry `stopping`:** The implementation and ADR/living documentation now distinguish entry `running`/`stop_failed` (T18/T19) from entry `stopping` (T10/T11/T12). The diagram and invariants were updated, and the four-case confirmed/unconfirmed cancel/timeout test exists at `tests/unit/test_chat.py:7089-7251`. However, the GH-572 record and manifest were not fully aligned, as detailed below.
- **Earlier criteria:** Reduced/listed job fields, single `state` plus `stop_reason`, schema-v2 projection, one lifecycle thread with `Event.wait(timeout)`, central late-event gate, and the module-head lock order remain intact. I found no new lock-order violation. Cancel/timeout/cancel-during-timeout/natural-exit coverage remains present, with no test-side `time.sleep` dependency greater than one second.

## Findings

### 1. Medium — Trailing carriage returns bypass the queue line-size limit

**Location:** `src/vibe/vibe_chat.py:1681-1686`, with delivery at `1709-1715`.

`_queued_line_within_limit()` now uses:

```python
measured = measured.rstrip("\r")
```

This removes **all** trailing carriage returns before measuring. A valid JSON line whose actual byte length exceeds `STREAM_MAX_LINE_BYTES` can therefore be accepted by appending enough `\r` characters before the final `\n`. The original, unshortened value is then appended to `lines` and delivered to event processing; `event_parts()` strips the trailing whitespace and can parse it normally.

This violates the required above-limit rejection and is inconsistent with the descriptor path, which checks the raw byte length before removing line endings. Existing boundary tests do not cover CRLF or repeated trailing carriage returns.

**Required correction:** Exclude only the actual line terminator: at most one trailing `\n`, followed by at most one trailing `\r`. Do not use unrestricted `rstrip("\r")`. Add queue and descriptor tests for CRLF and for an over-limit line padded with multiple carriage returns, verifying that it is rejected and not delivered.

### 2. Medium — GH-572 record and manifest still contradict the corrected fail-closed outcomes

**Location:** `docs/features/GH-572.md:74-79` and `100-104`, contradicted by the newer clarification at `165-169`; `docs/import-manifest.json:16`.

The current GH-572 “Decisions” section still says that confirmed fail-closed stops become `error`/`job.failed` with lifecycle detail, without excluding entry state `stopping`. The round-1 fix paragraph repeats the same unqualified claim. The manifest likewise still says `bestaetigter Stopp -> error/job.failed mit Detail`.

That is incorrect for entry `stopping`: confirmed cancel becomes `cancelled`/`job.cancelled` under T10, and confirmed timeout becomes `error`/`job.timeout` under T11. The ADR, living documentation, and new round-3 record section have the correct distinction, so the record and manifest are internally inconsistent as well as inconsistent with the code.

**Required correction:** Qualify the generic T18/T19 outcome as applying only to entry `running`/`stop_failed`, and document the T10/T11/T12 entry-`stopping` outcomes in the current GH-572 decision text and manifest. Clarify or annotate the older round-1 paragraph so it is not read as the current contract.

Verdict: CHANGES REQUIRED
