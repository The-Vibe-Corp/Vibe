# GH-474 independent review — round 1

## Scope and evidence

Reviewed HEAD `f8dac1b` against the complete uncommitted change set: the six modified files listed in the ticket handoff plus new `docs/features/GH-474.md`. I inspected the production diff, tests, living documentation, manifest, known-issues entry, and new feature record. `git diff --check f8dac1b` is clean. I made no changes and did not run tests; all test results below are **supplied**, not reproduced.

## Acceptance assessment

- **Cancel/timeout stops the whole job tree, with process confirmation and no contradictory completion:** **NOT VERIFIED**. The supplied tests cover static POSIX trees successfully, but High findings 1 and 3 describe paths that can falsely confirm termination or signal the wrong process.
- **Reject replacement while an old process is not demonstrably ended; leave foreign processes untouched:** **NOT VERIFIED**. High findings 2 and 3 provide concrete counterexamples.
- **Test-first evidence:** **NOT VERIFIED**. No pre-fix failing run is supplied or recorded.

## Supported normal-path evidence

The supplied 86-test `tests.unit.test_chat` run supports the ordinary, fully observable POSIX case:

- Real leader/child/grandchild trees with a descendant in a new session are exercised for cancel and timeout, including process-death checks and a living outsider (`tests/unit/test_chat.py:1808-1887`).
- Late-text suppression, unconfirmed-stop visibility, replacement rejection during the grace period, and persisted `job.stop_failed` fields are asserted (`tests/unit/test_chat.py:1676-1729`, `1750-1805`, `1889-2041`). The modified existing unconfirmed-cancel assertions were strengthened, not weakened.
- Supplied `test_core_cleanup`, Ruff formatting, `quick`, and `package` results are green. Real bwrap remains untested because the sandbox cannot run it; this alone is not a blocker because the ticket permits process-tree/process-group modeling.

## Blockers

### 1. High — Tree confirmation fails open when descendants cannot be enumerated

**Locations:** `src/vibe/vibe_chat.py:736-740`, `783-814`, `825-855`, `918-957`, especially `804-813` and `944-957`; non-POSIX signalling at `884-891`.

If the leader exits **before** tracker capture, a descendant that called `setsid` may already have been reparented. The root is then absent from `tracker["pids"]`, PPID traversal cannot rediscover that descendant, and only the leader’s old group is retained. Once the leader and that group are gone, `_tree_gone` returns `True` even though the descendant’s new session/group survives. The job can therefore become `cancelled` or `error/job.timeout` and permit replacement while an old job process remains.

The same fail-open behavior exists on non-POSIX: after the leader handle exits, `_tree_gone` returns `True` without checking children. POSIX systems without usable `/proc`, such as macOS, can likewise miss new-session descendants. Additionally, every `/proc/<pid>/stat` `OSError`, including permission or transient I/O errors, is treated as process death at `921-923`.

**Required correction:** Fail closed whenever complete tree membership cannot be established; do not equate unreadable or unknown with dead. Use OS-enforced containment or reliable platform-specific tree tracking—such as cgroup/PID-namespace/subreaper containment on Linux and an appropriate job-object/tree mechanism elsewhere. Add regressions for a leader that exited before capture with a surviving new-session child, unreadable `/proc`, and the no-`/proc`/non-POSIX fallback; these must remain blocking rather than terminal.

### 2. High — Persisted orphan recovery can authorize a replacement while a new-session descendant lives

**Locations:** `src/vibe/vibe_chat.py:443-464`, `615-668`, `688-726`, `1502-1504`.

The persisted record contains only `agent_pid` and `agent_pgid`; the new tree tracker and stop reason are process-local. `_reconcile_orphan` still asks only whether that leader/root group is alive.

A second dashboard process can therefore do the following during the first process’s stop grace period:

1. Read the persisted `running` record after the leader and root group exit.
2. Miss the still-live descendant in its new session/group.
3. Reconcile the record to terminal `error/job.failed`.
4. Spawn a replacement because `_running_job` now returns false.

This requires no owner crash: a differing `owner_instance` is sufficient. It directly violates the old-job rejection criterion for direct OpenCode/sandbox-off runs and whenever bwrap’s parent-death guarantee is not sufficient. Documenting the limitation in `docs/features/GH-474.md:93-98` does not satisfy the acceptance criterion.

**Required correction:** Make orphan reconciliation use the same reliable whole-tree containment/identity model as local stopping. At minimum, persist stopping state and conservatively keep replacement blocked whenever complete descendant termination cannot be demonstrated. Add a second-process/`JOBS.clear()` regression with a dead leader and root group but a living new-session descendant.

### 3. High — PID/PGID reuse races can signal foreign processes

**Locations:** `src/vibe/vibe_chat.py:898-915`, `930-940`.

The start-time check and `os.kill` are separate operations. A captured PID can exit and be reused after the `/proc` check but before `os.kill`, so start-time matching does not atomically protect the signal. More broadly, stored numeric PGIDs are passed to `killpg` without proof that the group still belongs to the captured tree. During the grace period, an empty group can disappear and its ID can be reused by an unrelated session, which is then signalled. `_tracker_group_alive` also treats any member of a reused PGID as the old job.

The living-outsider tests do not exercise either identity-transition race, so the claim that foreign processes are “never” signalled is unsupported.

**Required correction:** Use atomic process identity such as Linux pidfds for captured PIDs and OS-owned containment for group/tree signalling. Do not rely on check-then-`kill`/`killpg` sequences for foreign-process safety; fail closed where atomic ownership cannot be established. Add controlled PID- and PGID-reuse interleaving tests.

### 4. Medium — Monitor exit during an active stop can strand a timed-out job permanently

**Locations:** `src/vibe/vibe_chat.py:1124-1131`, `1137-1154`, `1343-1359`, `1372-1385`.

The monitor returns whenever it observes `pending=True` and `stop_active=True`. If the stop owner subsequently fails confirmation and clears `stop_active`, no monitor remains to re-evaluate a later process exit. The watchdog has also exited. For a timeout, a cancel request cannot take over because `_acquire_stop` rejects cancel while the stored reason is `timeout`.

Consequently, the job can remain `running/job.stop_failed` and reject replacements indefinitely even after the old tree is gone, contrary to the documented “later confirmed exit finalizes” behavior.

**Required correction:** Coordinate a monitor retry/final check after the stop owner finishes, or provide an explicit safe re-evaluation path for the stored stop reason. Add a deterministic test where the monitor exits during an active stop, confirmation fails, and the process exits afterward.

### 5. Medium — Late OpenCode session persistence is still outside stop coordination

**Location:** `src/vibe/vibe_chat.py:1157-1172`.

`_capture_session` checks `stop_reason` under `JOBS_LOCK`, releases the lock, and only then calls `set_opencode_session`. Cancel/timeout can be requested between those steps, yet the old session ID is still written afterward. This contradicts the new documentation’s late-session suppression claim and can overwrite session state associated with a newer job.

**Required correction:** Serialize the state/stop check and session-file write using the existing `JOBS_LOCK → STORE_LOCK` order, or use an equivalent generation-aware atomic check. Add a paused-write race test.

### 6. Medium — Required test-first evidence is missing

**Location:** `docs/features/GH-474.md:64-75`; supplied check list.

Only post-implementation green runs are recorded. The project requires changed testable behavior to be run against the pre-fix code and observed failing for the intended reason, unless existing coverage already proves an unchanged contract. No such red run or existing-failing-case evidence is supplied.

**Required correction:** Supply the focused pre-fix failure evidence for the changed stop/old-job behavior, followed by the corresponding post-fix result.

### 7. Medium — The required full verification result remains red

**Locations:** `docs/features/GH-474.md:72-75`, `docs/known-issues.md:74-81`.

The supplied authorized full rerun exited 7. The isolated 204-test pass and known-issues entry are useful diagnosis, but they do not turn the required pre-review `full` result into green or `BASELINE-OK`; no baseline override was supplied.

**Required correction:** Resolve the temporary-directory teardown flake and obtain an authorized green full result, following the project’s prohibition on baselining this flake. An isolated module rerun is not a substitute for the configured gate.

## Minor suggestions

None.

Verdict: CHANGES REQUIRED
