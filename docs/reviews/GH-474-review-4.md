# GH-474 independent review — round 4

## Scope and evidence

Reviewed the complete working-tree change set against `f8dac1b` on `feature/korbat/gh-474`: all six modified files and the four new files (`docs/features/GH-474.md` and reviews 1–3). `git status --short` shows no additional changes, and `git diff --check f8dac1b` is clean. I made no changes and ran no tests.

The following results are **supplied, not reproduced**: 115 chat tests passing, four concurrent 115-test copies, documented test-first red runs, `test_core_cleanup` and Ruff checks, and `quick`, `full`, and `package` exiting 0. The supplied `full` result reports 4875 tests across 126/126 modules with no baseline override. Real bwrap remains unexercised; the new delayed-descendant tests also explicitly disable the assistant sandbox (`tests/unit/test_chat.py:820-825`).

## Blocking findings

### 1. High — The job token is stripped by the actual bwrap sandbox, so round-3 blocker 1 is not fixed for the ticket’s primary process tree

**Locations:** `src/vibe/vibe_chat.py:2123-2129`; `src/vibe/vibe_assistant.py:70`, `412-430`, `490-524`; `tests/unit/test_chat.py:820-825`.

`start_job` constructs the bwrap argv before adding `VIBE_CHAT_JOB_TOKEN` to the outer `Popen` environment. The wrapper uses `--clearenv` and reconstructs the inner environment exclusively from `sandbox_env()` through explicit `--setenv` arguments. Neither `ENV_PASSTHROUGH` nor `command_env()` includes the job token.

Consequently, the outer bwrap process receives the token, but inner `opencode` and its descendants do not. Once the captured outer leader exits and inner processes are reparented, the new token scan cannot rediscover delayed inner descendants. The original delayed-fork/reparenting problem therefore remains for the actual sandbox; safety again depends on unverified bwrap parent-death containment rather than the implemented continuous identity.

The new tests cannot detect this because they force `VIBE_ASSISTANT_SANDBOX=off` and directly inherit the outer environment. The claims that delayed forks are continuously discoverable are correspondingly inaccurate in `docs/features/GH-474.md:8-21`, `59-65` and `docs/features/current/support-chat.md:212-217`, `276-288`.

**Required correction:** Explicitly propagate only this token through the sandbox’s `--setenv` construction, making it available when `wrap`/`bwrap_argv` builds the argv, or use verified OS-enforced containment instead. Add a sandbox-enabled regression using the existing clear-environment bwrap model, with a delayed new-session fork after initial persistence and leader exit/reparenting. Correct the documentation to match the verified mechanism.

### 2. High — A fork after the final scan but before `_tree_gone` is still missed, allowing terminal completion with a live descendant

**Locations:** `src/vibe/vibe_chat.py:1314-1352`, `1390-1408`, `1903-1922`; insufficient ordering coverage at `tests/unit/test_chat.py:1549-1583`, `1629-1681`, `3662-3769`, `3885-3957`.

`_wait_stopped` and the natural/stream-error monitor loop call `_scan_tree()` and then independently call `_tree_gone()`. `_tree_gone` checks only the already captured `pids`; it performs no token scan and does not establish that membership remained complete between those operations.

A concrete sandbox-off counterexample is:

1. The leader has exited and a previously captured child `P` remains alive.
2. The monitor’s final `_scan_tree` snapshots `P`, with no new child yet.
3. After that snapshot, `P` forks `C` into a new session and exits before `_tree_gone`.
4. `C` inherits the token but was never added to `tracker["pids"]`.
5. `_tree_gone` observes the leader and `P` gone, returns `True`, and the monitor persists `done`/`job.exit` or `job.failed`. A replacement can then start while `C` lives.

The same transition exists during cancel/timeout confirmation. The new tests create and initialize the delayed child before the next polling scan; they do not pause between the final scan and confirmation.

**Required correction:** Use OS-enforced containment or another mechanism that makes fork/exit versus confirmation race-safe. Another independent `/proc` snapshot alone only narrows this TOCTOU window. Add deterministic regressions that pause after the last scan, fork and reparent a child, exit its parent, and only then permit confirmation; terminal completion and replacement must remain blocked.

### 3. Medium — Round-3 blocker 3 remains open: existing real-PID success tests still lack the usability guard

**Locations:** `tests/unit/test_chat.py:5994-6047` and `6048-6097`; compare the actual probe at `89-114` and the guarded case at `6099-6102`. Production refuses real-PID signalling without usable pidfd at `src/vibe/vibe_chat.py:1077-1078`, `1235-1240`.

`test_initial_persist_failure_waits_for_delayed_sigterm_exit` and `test_initial_persist_failure_escalates_sigterm_ignoring_process` use real processes and expect confirmed termination plus terminal `error`/`job.failed`, but have no `linux_pidfd_tree_available()` guard. These are pre-existing tests whose success contract is changed by this package. On macOS or Linux without permitted pidfd, production intentionally sends no signal and leaves the job blocking, so both tests fail instead of exercising either a guarded success path or an explicit fail-closed contract.

**Required correction:** Apply the actual usability guard to both tests, or split them into guarded pidfd-success cases and separate no-pidfd fail-closed assertions. Re-audit all real-PID success-path tests rather than only the newly added root-exit cases.

## Other round-3 follow-up

- **Monitor stream errors:** the direct finalization is removed. Exceptions now enter the common completion loop and `job.failed` is emitted only after its tree check (`src/vibe/vibe_chat.py:1832-1941`), with a real-tree regression at `tests/unit/test_chat.py:3969-4024`. Effective safety remains subject to finding 2.
- **Failed stop persistence:** the injected-write-failure path now aborts before signalling and exposes blocking `job.stop_failed` (`src/vibe/vibe_chat.py:1524-1635`), with coverage at `tests/unit/test_chat.py:4030-4140`. This specific blocker is resolved, subject to the separate identity limitations above.
- **Real non-POSIX PIDs:** handle-based signalling is restricted to PID-less fakes; real PIDs return without signalling on non-POSIX (`src/vibe/vibe_chat.py:1222-1240`). The real-PID and fake-handle regressions are present at `tests/unit/test_chat.py:4146-4222`. This blocker is resolved.
- **Minor documentation inventory omission:** `stop_reason` and `agent_tree` are now included at `docs/features/current/support-chat.md:145-148`. Resolved.

## Acceptance assessment

- **Cancel/timeout stops the whole job tree with confirmation and no contradictory completion:** **NOT VERIFIED** because of findings 1 and 2. The supplied tests support static trees and the specific coordinated delayed-fork orderings, but not the actual clear-environment sandbox or the final-scan/fork transition.
- **Reject replacement while an old process is not demonstrably ended; leave foreign processes untouched:** **NOT VERIFIED** because false confirmation can permit replacement. The supplied pidfd and living-outsider signalling support the ordinary foreign-process signalling path; no new foreign-process signalling defect was found.
- **Test-first and required verification evidence:** supported by the supplied records for the current Linux environment, not independently reproduced. Platform coverage remains incomplete because of finding 3, and real bwrap remains unexercised as disclosed.

## Optional suggestions

None.

Verdict: CHANGES REQUIRED
