# GH-570 independent review — round 1

## Change set reviewed

Reviewed the complete uncommitted change set on `feature/korbat/gh-570` against starting commit `4c13bd0`: all seven modified files from `git diff 4c13bd0`, plus the complete untracked `docs/features/GH-570.md`. `git status --short` shows no additional changes. I made no changes and ran no tests.

## Acceptance criteria and technical evidence

- **Variant B — satisfied.** Jobs use `start_new_session=True` (`src/vibe/vibe_chat.py:1674-1699`), and the stop path signals both leader and job process group with SIGTERM/SIGKILL escalation, then requires leader exit and an empty group (`vibe_chat.py:1032-1086`). `enable_child_subreaper()` implements Linux `PR_SET_CHILD_SUBREAPER` best effort (`vibe_chat.py:614-631`) and is called from the actual dashboard `__main__` startup path (`src/vibe/vibe_web.py:5155-5167`). Adopted direct children are collected, signalled, and reaped best effort, with pre-spawn baseline and other active job PIDs/groups protected (`vibe_chat.py:656-841,1867`).
- **Stop safety and existing semantics — supported.** Invalid, zero, negative, and boolean PIDs are rejected by `_owner_pid`; both group-selection and signalling refuse the caller's own process group (`vibe_chat.py:401-409,701-735`). Existing fake-process tests exercise handle-only cancellation without a real PID. Leader reaping, adopted-zombie reaping, empty-group confirmation, blocking `job.stop_failed`, replacement prevention, and delayed watcher finalization remain connected. The supplied 97-test chat suite covers cancel, timeout, replacement, persistence, and watcher behavior. No `/proc/<pid>/environ` token mechanism, job token, or old full process-tree tracker was reintroduced; the existing source-contract test remains present.
- **Documentation — satisfied.** `docs/features/current/support-chat.md:388-426` contains the exact required section **“Garantien und Grenzen”**, separates guarantees from best-effort behavior, explicitly names descendants with their own session/process group as a boundary, states that proving no survivor is a non-goal, and documents the deliberate omission of optional `systemd-run --scope`/`cgroup.kill`. The ADR, feature record, README index, and manifest entry are present and substantially consistent.
- **Empty process group after Cancel — satisfied.** `test_cancel_empties_the_unsandboxed_job_process_group` uses a real unsandboxed job and a readiness-synchronized grandchild that ignores SIGTERM. It asserts `cancelled`/`job.cancelled`, leader termination, and `killpg(pgid, 0)` failure, which also excludes remaining zombies. The separate dashboard subprocess probe verifies actual orphan adoption rather than merely checking the `prctl` return value. The test diff is additive; existing assertions were not weakened.

## Supplied verification and evidence limits

The supplied results show the two new tests failing before implementation for the intended reason, then `test_chat` passing with 97 tests OK and one bwrap skip. The 38 documentation/manifest/code-quality/web tests and both `quick` and `package` passed. The authorized `full` run exited 7 solely for the Ruff formatting regression; after the formatting-only correction, the affected format test, chat suite, `quick`, and `package` passed, with the manifest size/hash refreshed.

Not repeating `full` after that isolated formatting-only fix is acceptable under the project's narrow-fix rule; it is not a blocker. The final state therefore has no supplied green `full` run, and the real bwrap namespace case remained skipped, but neither fact is misrepresented in `GH-570.md`. Manifest correctness is supported by the supplied post-fix `quick`/`package` results. No secrets or unrelated artifacts were found in the reviewed diff.

## Findings

No Critical, High, or Medium findings.

**Minor suggestion, not required:** `docs/features/current/support-chat.md:312-318` still describes cancellation/timeout in older leader-only terms, and the guarantee at `:393-405` would be clearer if explicitly scoped to POSIX platforms. The new normative “Garantien und Grenzen” section is correct; aligning these older/general statements would avoid ambiguity without changing behavior.

Verdict: PASS
