# GH-572 focused re-review — round 5

## Scope and supplied evidence

Reviewed the complete current uncommitted change set against `57ae45a`, including untracked `docs/features/GH-572.md`; only the eight requested files are present.

Supplied results, not rerun by me: two focused tests repeated 3×, 137 chat tests plus 31 assistant-integration tests green, final full run of 4977 tests with 127/127 modules green, and quick/ruff/manifest checks OK. My `git diff --check 57ae45a` was clean.

## Round-4 resolution status

- **Line-terminator measurement:** Resolved. Descriptor processing removes at most one trailing CR after LF splitting, and queue processing removes at most one trailing LF followed by at most one trailing CR (`src/vibe/vibe_chat.py:1669-1698`). Partial-buffer and EOF checks use the same rule (`1738-1804`). Multiple remaining CR bytes therefore count toward the limit.
- **Tests:** LF and CRLF below/at/above-limit cases and multiple-CR-padded rejection are covered on both paths at `tests/unit/test_chat.py:3496-3572`. The helpers close the descriptor or stop/join the pump appropriately (`1650-1707`).
- **Fail-closed documentation:** The current GH-572 decision text now correctly limits generic T18/T19 `error`/`job.failed` handling to entry `running`/`stop_failed` and documents entry `stopping` as T10/T11/T12 (`docs/features/GH-572.md:74-82`). The historical round-1 paragraph is explicitly marked as historical and points to the current contract (`103-113`). ADR and living documentation are aligned.
- **Other acceptance criteria:** Reduced/listed job fields, single `state` plus `stop_reason`, schema-v2 projection, one lifecycle thread with `Event.wait(timeout)`, central late-event gate, and lock-order documentation remain intact. I found no new lock-order violation. Cancel/timeout/cancel-during-timeout/natural-exit coverage remains present, with no test-side `time.sleep` dependency greater than one second.

## Remaining finding

### Medium — The manifest still contains the contradicted fail-closed claim

**Location:** `docs/import-manifest.json:16`.

The GH-572 manifest entry still says, without qualification:

> `bestaetigter Stopp -> error/job.failed mit Detail`

That is incorrect for entry state `stopping`, where confirmed cancel becomes T10 `cancelled`/`job.cancelled` and confirmed timeout becomes T11 `error`/`job.timeout`.

The same manifest line later contains the correct ADR summary—T18/T19 only for entry `running`/`stop_failed`, and entry `stopping` mapped to T10/T11/T12—so the entry is now internally contradictory rather than fully aligned. The round-4 documentation blocker is therefore only partially resolved.

**Required correction:** Qualify or remove the earlier unqualified claim in the manifest’s implementation description, explicitly limiting generic `error`/`job.failed` to entry `running`/`stop_failed` and stating the entry-`stopping` T10/T11/T12 outcomes. Rerun the manifest check after editing.

## Minor suggestion

The final 4977-test full result is correctly recorded in `docs/features/GH-572.md:250-252`, but the GH-572 manifest entry still ends its evidence at `verify quick` and contains no 4977/full-run result. Mirroring that final result in the manifest would keep the evidence consistent.

Verdict: CHANGES REQUIRED
