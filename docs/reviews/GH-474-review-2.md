# GH-474 independent review — round 2

## Scope and evidence

Reviewed the complete current working-tree change set against `f8dac1b`: all six modified files plus new `docs/features/GH-474.md` and `docs/reviews/GH-474-review-1.md`. `git status --short` shows no additional files, and `git diff --check f8dac1b` is clean.

I did not modify files or run tests. All test and gate results below are **supplied**, not reproduced. Real bwrap remains unexercised because the sandbox cannot create the required user namespaces; the real POSIX new-session process-tree model is relevant evidence, but does not cover the interleavings below.

## Round-1 blocker follow-up

- **Blocker 3 — PID/PGID reuse signalling:** resolved in the reviewed implementation. Real POSIX tree signalling uses pidfds with start-time checks, and numeric `killpg`/check-then-`kill` tree signalling is removed (`src/vibe/vibe_chat.py:1067-1145`). The supplied stale-starttime and no-numeric-`killpg` tests support this.
- **Blocker 4 — monitor exit during active stop:** resolved for reliable trackers by `_watch_failed_stop` (`src/vibe/vibe_chat.py:1438-1473`), with supplied timeout/cancel regressions.
- **Blocker 5 — late session capture:** resolved by holding `JOBS_LOCK` across the stop check and session write (`src/vibe/vibe_chat.py:1476-1494`), with the supplied paused-write ordering test.
- **Blocker 6 — test-first evidence:** supported by the supplied red/green record in `docs/features/GH-474.md:90-103`.
- **Blocker 7 — red full gate:** resolved by the supplied green `full` run and deterministic teardown change; no baseline override was reported.
- **Blockers 1 and 2 remain open**, as detailed below.

## Blocking findings

### 1. High — Tree confirmation still fails open during capture and on partial `/proc` read failures

**Locations:** `src/vibe/vibe_chat.py:914-922`, `954-965`, `991-1016`, `1157-1186`.

Two concrete counterexamples remain:

1. `_new_tree_tracker` reads and records a live root at lines 954-960, then calls `_scan_tree` at line 965. If the root exits between those operations, its new-session child is reparented before the PPID snapshot. The root is absent from the table and the child is no longer reachable through the captured PPID chain. Nothing marks the tracker unreliable. `_tree_gone` subsequently checks only the captured root, observes it missing, and returns `True` at line 1186 while the child survives. The new regression at `tests/unit/test_chat.py:2247-2297` covers a root already absent at the initial read, not this after-read/before-scan interleaving.

2. `_proc_table` silently omits every numeric `/proc` entry whose stat read or parse returns `None` (`src/vibe/vibe_chat.py:914-922`). A `PermissionError` or transient read failure for a descendant therefore produces an incomplete table without making the tracker unreliable. Once the root exits, confirmation again examines only the successfully captured PIDs and can report the tree gone.

**Impact:** cancel or timeout can become terminal `cancelled`/`job.cancelled` or `error`/`job.timeout` while an old descendant remains alive, permitting a replacement. This leaves round-1 blocker 1 and both acceptance criteria unresolved.

**Required correction:** use reliable OS-enforced containment or an equivalent race-safe tree mechanism for leader-exit/fork transitions. Additionally, propagate non-disappearance `/proc` read/parse failures from `_proc_table` into tracker reliability instead of silently treating the snapshot as complete. Add deterministic regressions for the root-exit window after line 954 and for a single unreadable descendant during an otherwise readable `/proc` scan; both must remain blocking.

### 2. High — Old-job protection still falls back to leader/group checks before stop acquisition, and normal monitor completion ignores descendants

**Locations:** `src/vibe/vibe_chat.py:731-742`, `1351-1365`, `1665-1691`, `1848-1851`, `1895-1896`; explicitly acknowledged in `docs/features/GH-474.md:134-139`.

The persisted `agent_tree` is created only when a stop is acquired. A new job initially has `stop_tracker=None`, and its initial persisted record therefore has no usable tree. If the owner dies before cancel/timeout, `_reconcile_orphan` takes the legacy path: once the leader and root group are gone, it reconciles to `error/job.failed` even if a new-session descendant survives. The feature document explicitly retains this behavior and relies on sandbox parent-death guarantees; that does not cover direct OpenCode/sandbox-off runs and does not satisfy round-1 blocker 2’s required fail-closed behavior.

There is also a same-process path requiring no crash: when no stop is pending, `_monitor` finalizes `done` or `job.exit` solely from the leader’s `wait()` result (`src/vibe/vibe_chat.py:1651-1691`). If a leader exits while a new-session descendant survives but has closed the inherited output stream, the monitor marks the job terminal and `start_job` can spawn a replacement while that descendant remains alive. The leader-exit regression deliberately keeps stdout open in the child (`tests/unit/test_chat.py:1356-1361`), so it does not exercise this path.

**Impact:** a replacement can run concurrently with an old job process, violating the second acceptance criterion.

**Required correction:** establish and persist reliable tree identity from job spawn, not only at stop acquisition; prevent normal monitor finalization until the whole tree is demonstrably gone or remains safely blocked. New-format records without reliable tree knowledge must not fall back to leader/group-only authorization. Add regressions for owner loss before stop and natural leader exit with a surviving detached-output new-session descendant.

### 3. Medium — POSIX-only test guards guarantee failures on supported macOS systems

**Locations:** `tests/unit/test_chat.py:2010`, `2050`, `2091`, `2138`, `2187`, `2246`, `2299`, `2353`, `2412`, and the pre-existing direct-stop case at `4793`; `src/vibe/vibe_chat.py:950-953`, `1096-1097`; cross-platform contract at `SPEC.md:25`.

These tests guard only on `os.name == "posix"`, which includes macOS. On macOS, `/proc` and pidfd are normally unavailable, so production deliberately marks the tracker unreliable and `_signal_tree` returns without signalling. The new tests nevertheless expect successful cancellation/timeout and dead descendants; the older `_stop` test expects `child.wait()` to finish. They will therefore fail or time out rather than exercise the documented fail-closed behavior.

**Impact:** the configured unit suite is not portable to a platform the project explicitly supports, and the older direct-stop contract regresses there.

**Required correction:** provide the appropriate platform backend, or explicitly distinguish Linux/pidfd success tests from other-POSIX fail-closed tests using usability conditions, and reconcile the older direct `_stop` test with the intended platform contract. Do not merely remove the assertions.

## Acceptance assessment

- **Cancel/timeout stops the whole job tree with process confirmation and no contradictory completion:** **NOT VERIFIED** because of finding 1. The supplied 97-test run supports the ordinary fully observable static-tree path and the revised stop coordination, but not the failing interleavings above.
- **Reject replacement while an old process is not demonstrably ended; leave foreign processes untouched:** **NOT VERIFIED** because of findings 1 and 2. The pidfd/no-`killpg` implementation supports the foreign-process signalling portion, but replacement protection remains unsafe.
- **Test-first and required verification evidence:** supported by the supplied records: initial and round-1 red runs, 97 chat tests OK, `quick` exit 0, `full` exit 0 with 4857 tests and no baseline override, and `package` exit 0.

No optional minor suggestions.

Verdict: CHANGES REQUIRED
