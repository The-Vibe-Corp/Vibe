# GH-569 independent review — round 1

Reviewed the complete working-tree change set against `7226ba1`: seven modified files plus untracked `docs/features/GH-569.md`, including production code, tests, manifest, SPEC.md, and the lifecycle ADR. No files were modified and no tests were run.

## Findings

**Critical / High:** None.

**Medium — Generic failed-stop regression coverage was deleted with the tracker tests**  
**Location:** `tests/unit/test_chat.py` change set; compare the deleted `StopConfirmationProcess` cases with the remaining tests at lines 1652–2084.  
**Impact:** The deletion removes not only obsolete `/proc` assertions but also coverage for still-binding ADR behavior:

- `test_timeout_finalizes_after_monitor_exit_during_active_stop`
- `test_cancel_finalizes_after_monitor_exit_during_active_stop`
- `test_cancel_takes_over_unconfirmed_timeout_stop`
- the stop-persistence-before-signal portion of `test_failed_stop_persistence_before_signal_aborts_and_keeps_tree_blocking`

The new tests cover direct waits and stops that never confirm, but none lets a stop reach `job.stop_failed` and then reports leader exit. Thus delayed watcher finalization, cancel takeover, and the ADR T5/T12/T13 transitions lack direct verification; the supplied green full run could miss a regression there. Delayed post-`stop_failed` cancel/timeout ordering is **NOT VERIFIED**.

**Required correction:** Restore or adapt these generic cases using `ControlledLeader` with coherent `wait()`/`poll()` semantics. In particular, exhaust both grace periods, confirm `running`/`job.stop_failed`, then finish the leader and assert the stored cancel/timeout outcome. Retain a persistence-failure case proving no signal is sent. Tracker-specific assertions can remain deleted.

## Supported criteria and evidence

- **Direct leader-ended-before-terminal ordering:** Supported by `_stop_confirmed()` and `_run_owned_stop()` (`src/vibe/vibe_chat.py:773-809,940-960`) and the controlled-leader cancel/timeout/SIGKILL tests at `tests/unit/test_chat.py:1897-2028`. The delayed watcher path is subject to the Medium finding above.
- **Replacement only after old leader ended:** Supported by the start lock and `_running_job()` gate (`src/vibe/vibe_chat.py:729-737,1524-1526`) plus replacement-blocking tests at lines 1652–1705, 1726–1781, 1839–1895, and 2030–2084.
- **Diff reduction:** Supported. Tracked diff: **1264 additions / 7144 deletions**, before counting the 74-line new feature document. `vibe_chat.py` is now 1675 lines / 58,896 bytes versus 2376 lines / 86,862 bytes at `ec77a7d`; its diff against that commit is 296 additions / 997 deletions.
- **No `/proc/<pid>/environ` reads; tracker/token removal:** Supported by source inspection and searches. No production matches remain for the tracker helpers, pidfd calls, `VIBE_CHAT_JOB_TOKEN`, `job_token`, `agent_tree`, or `/environ`. Remaining `stop_token` is internal stop serialization, and `_is_zombie()` supports orphan leader/group liveness rather than tracker churn.
- **SIGTERM/grace/SIGKILL and blocking `stop_failed`:** Implementation is bounded and ordered correctly by inspection; unconfirmed stops remain `running`/`job.stop_failed` and block replacement.
- **Documentation:** Current support-chat documentation and ADR consistently describe the leader model and R-2 non-goal, apart from the optional wording suggestion below. Historical ticket/review references to `agent_tree` are intentionally historical.

## Supplied verification and evidence gap

Supplied, not rerun: focused chat tests **91 OK / 1 skipped**, assistant tests **78 OK / 5 skipped**, `verify.sh quick` **exit 0**, `verify.sh package` **exit 0**, and authorized `verify.sh full` **exit 0** with **4929 tests, 127/127 modules, 0 failed**.

The real bwrap test at `tests/unit/test_chat.py:2142-2265` appropriately uses a SIGTERM-ignoring inner child and a lock to detect survival. Its supplied skip has an explicit namespace-probe reason, as the ticket permits. Actual kernel child-namespace cleanup is therefore **NOT VERIFIED in this environment**, but this skip alone is not a blocker.

## Minor suggestions

- `tests/unit/test_chat.py:163`: stale `FakeProcess` docstring still names removed `_stop`; refer to `_signal_leader`/`_stop_confirmed`.
- `docs/features/current/support-chat.md:155-157`: “every job … via its `bwrap` leader” also covers unsandboxed jobs; say “job leader (`bwrap` when the sandbox is active).”

Verdict: CHANGES REQUIRED
