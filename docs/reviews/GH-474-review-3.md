# GH-474 independent review — round 3

## Scope and evidence

Reviewed the complete working-tree change set against `f8dac1b` on `feature/korbat/gh-474`: all six modified files and the three new files (`docs/features/GH-474.md`, `docs/reviews/GH-474-review-1.md`, and `docs/reviews/GH-474-review-2.md`). `git status --short` shows no additional changes, and `git diff --check f8dac1b` is clean. I made no changes and ran no tests.

The following results are **supplied, not reproduced**: 106 chat tests OK; documented test-first red runs; `quick`, `full`, and `package` exit 0; and `full` reporting 4866 tests across 126/126 modules with no baseline override. Real bwrap remains unexercised, as disclosed. The POSIX models are relevant evidence, but several helpers pre-create the complete tree before returning from the spawn wrapper (`tests/unit/test_chat.py:1342-1352`, `1462-1486`), unlike a real `Popen` return.

## Round-2 blocker follow-up

- The specific partial-`/proc` and initial root-recheck cases now have implementation and regressions (`src/vibe/vibe_chat.py:922-929`, `974-979`; `tests/unit/test_chat.py:2763-2966`). They do not close the remaining parent-exit/fork confirmation problem in finding 1.
- Spawn-time persistence, natural-completion waiting, and explicit-null `agent_tree` blocking are now present (`src/vibe/vibe_chat.py:732-743`, `1724-1767`, `1952`). The supplied static-tree cases support those narrow paths, but delayed descendants remain unsafe as detailed in finding 1.
- Success-path guards were improved, but the pidfd-unavailable contract is still not portable; see finding 3.

## Blocking findings

### 1. High — PPID snapshots still fail open across parent-exit/fork transitions; round-2 blockers 1 and 2 remain open

**Locations:** `src/vibe/vibe_chat.py:974-979`, `1009-1030`, `1187-1225`, `1273-1277`, `715-744`, `1739-1767`, `1952`.

The new root recheck only detects a root exit before that recheck. Subsequently, `_scan_tree` treats a missing captured parent as merely absent; it does not mark membership uncertain. `_tree_gone` likewise treats a vanished captured PID as dead and confirms using only the previously captured list.

A concrete cancel/timeout counterexample is:

1. The tracker contains the leader but not a future child.
2. The leader receives SIGTERM, forks a child into a new session, and exits before the next scan.
3. The child is reparented, so PPID traversal from the captured leader cannot rediscover it.
4. The next scan leaves the tracker reliable, and `_tree_gone` confirms the leader-only list as gone. The job can become `cancelled`/`job.timeout` while the child survives.

The same design leaves the round-2 orphan and natural-exit cases open for descendants created **after** the one-time capture at line 1952. There is no normal-running rescan. If the owner is lost before a stop, `_reconcile_orphan` checks only the stale persisted list. If the leader exits naturally, the monitor first rescans only after reparenting may already have occurred (`1753-1755`). Either path can authorize a replacement while a delayed new-session descendant lives. The new tests pre-create their descendants before initial capture and therefore do not exercise this ordering.

**Impact:** Both acceptance criteria remain violated: terminal completion can be reported with an old process alive, and orphan/natural completion can permit a concurrent replacement.

**Required correction:** Use OS-enforced containment or an equivalent race-safe, continuously valid tree identity for signalling, natural completion, and persisted orphan recovery. Another `/proc` recheck cannot reconstruct membership after reparenting. Add deterministic delayed-fork regressions for fork-on-SIGTERM before the next scan, post-persistence fork followed by owner loss, and post-persistence fork followed by natural leader exit.

### 2. High — Monitor stream failures still finalize without any tree confirmation

**Locations:** `src/vibe/vibe_chat.py:1691-1699`, `1327-1341`; insufficient coverage at `tests/unit/test_chat.py:3778-3784`.

An `OSError` or related exception from the real output stream directly calls `_finish(..., "error", code="job.failed")`. Unlike the revised normal-completion path, this path checks neither leader exit nor descendant termination. The existing broken-stream test uses a fake handle without a real process tree.

**Impact:** A real leader or descendant can remain alive after a stream error while the job becomes terminal and `start_job` accepts a replacement.

**Required correction:** Route monitor exceptions through the same stop/tree-confirmation state machine; do not terminally finalize a real job until its whole tree is demonstrably gone or safely blocked. Add a real-process broken-stream regression with a surviving descendant.

### 3. Medium — Round-2 platform blocker is only partially fixed

**Locations:** `tests/unit/test_chat.py:89-105`, `2857-2878`; `src/vibe/vibe_chat.py:864-870`, `961-962`.

The two root-exit capture tests still guard only on POSIX plus `/proc`, not `linux_pidfd_tree_available()`. On Linux with `/proc` but without pidfd, `_new_tree_tracker` returns before the patched `_proc_stat` is called, so `triggered["done"]` remains false and both tests fail at lines 2828-2831.

Additionally, the capability helper checks only whether pidfd functions exist; it does not establish that `pidfd_open` is permitted by the kernel/seccomp. Success-path tests can therefore still run on a system where the production signalling pass subsequently fails closed.

**Impact:** The configured unit suite remains platform-dependent, leaving round-2 blocker 3 unresolved.

**Required correction:** Apply an actual usability capability guard to every success-path pidfd test, including both root-exit cases, and probe `pidfd_open`/signal usability rather than callable presence alone. Retain separate explicit no-pidfd fail-closed tests.

### 4. Medium — Failed stop-state/tree persistence is ignored before signalling

**Locations:** `src/vibe/vibe_chat.py:1390-1404`, `1417-1440`, `1296-1308`.

`_persist_stop_locked` discards `_persist_job`’s result, and `_acquire_stop` proceeds to signal regardless. This contradicts the documented guarantee that refreshed tree identity is persisted before every signal.

**Impact:** After a write failure, a restarted or fresh process can read the older spawn-time record, miss a descendant added during the stop scan, reconcile the old job as failed, and allow a replacement while the stop is still in progress.

**Required correction:** Propagate persistence failure and abort before any signal, leaving the job visibly blocking. Add an injected-write-failure regression covering fresh-process recovery with a descendant discovered only during the stop refresh.

### 5. Medium — Real non-POSIX PIDs are signalled despite an unreliable tracker, contrary to the documented contract

**Locations:** `src/vibe/vibe_chat.py:959-962`, `1091-1113`; `docs/features/GH-474.md:15-18`.

For real PIDs, non-POSIX tracker creation returns `reliable=False`. `_signal_tree` nevertheless handles `os.name != "posix"` before checking reliability and calls `proc.terminate()`/`proc.kill()`.

**Impact:** On Windows, cancel/timeout can kill only the leader while descendants remain untracked and the job stays permanently blocking. This also makes the feature document’s claim that “no signals are sent from an unreliable tracker” inaccurate.

**Required correction:** Restrict handle-based signalling to the intended fake/no-PID path or implement an appropriate platform backend; real unreliable trackers must not emit leader-only signals. Correct the documentation and add a real-PID non-POSIX contract test.

## Acceptance assessment

- **Cancel/timeout stops the whole job tree with confirmation and no contradictory completion:** **NOT VERIFIED** because of findings 1 and 2.
- **Reject replacement while an old process is not demonstrably ended; leave foreign processes untouched:** **NOT VERIFIED** because of findings 1, 2, and 4. The supplied Linux pidfd tests support the ordinary foreign-process signalling path, but not these replacement counterexamples.
- **Test-first and required verification evidence:** Supported by the supplied records for the current Linux environment; not independently reproduced. Platform coverage remains limited by finding 3.

## Minor suggestions

- `docs/features/current/support-chat.md:145-148`: add `stop_reason` and `agent_tree` to the initial job-metadata field list; they are documented later but omitted from this inventory.

Verdict: CHANGES REQUIRED
