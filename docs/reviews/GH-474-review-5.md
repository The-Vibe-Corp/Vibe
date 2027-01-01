# GH-474 independent review — round 5

## Scope and evidence

Reviewed the complete working-tree change set against `f8dac1b` on `feature/korbat/gh-474`: seven modified files and five new files (`docs/features/GH-474.md` and reviews 1–4). `git status --short` shows no additional changes, and `git diff --check f8dac1b` is clean for the tracked diff. I inspected the production code, relevant tests, documentation, manifest, and previous reviews. I made no changes and ran no tests.

The following results are **supplied, not reproduced**: 119 chat tests passing, including four concurrent copies; assistant/sandbox/core-cleanup and Ruff checks; the documented test-first red runs; and `quick`, `full`, and `package` exiting 0. The supplied `full` result reports 4879 tests across 126/126 modules with no baseline override. Real bwrap remains unexercised because user namespaces are unavailable.

## Round-4 blocker follow-up

- **Blocker 1 — job token stripped by bwrap:** the production forwarding defect is resolved. `job_token` is threaded through `sandbox_env`/`bwrap_argv`/`run`/`wrap`, and only the explicit token is emitted as `VIBE_CHAT_JOB_TOKEN` through `--setenv` after `--clearenv` (`src/vibe/vibe_assistant.py:412-440`, `467-540`, `645-748`). `_assistant_argv` and `start_job` forward the per-job token (`src/vibe/vibe_chat.py:2041-2055`, `2131-2165`). The fake-bwrap regression checks the argv and delayed-child cleanup (`tests/unit/test_chat.py:4310-4418`).
- **Blocker 2 — fork during final confirmation:** **still open; see the High finding below.**
- **Blocker 3 — missing real-PID usability guards:** resolved. Both identified tests now use `linux_pidfd_tree_available()` (`tests/unit/test_chat.py:6473-6477`, `6531-6535`), whose probe actually opens and signals a pidfd (`tests/unit/test_chat.py:89-114`).

## Blocking finding

### High — Non-atomic `/proc` scanning can still confirm completion with a live descendant

**Locations:** `src/vibe/vibe_chat.py:959-960`, `1125-1209`, `1361-1375`, `1005-1016`, `1940-1961`; insufficient ordering coverage at `tests/unit/test_chat.py:1867-1887`, `4430-4619`.

`_scan_tree` first builds a `/proc` table and only later reads each process’s environment. `_tree_gone` returns `True` when that scan adds no PID and the recheck finds the previously tracked PIDs gone.

A concrete remaining interleaving is:

1. The reliable tracker’s captured leader/PIDs are gone, while delayed, reparented, token-bearing process **C** is not yet tracked.
2. C appears in the `_proc_table()` snapshot.
3. After that table is built but before C’s environment is read, C forks **D** into a new session and exits.
4. D is absent from the table. Reading C now returns `"none"` through the `FileNotFoundError` path, so no PID is added and reliability remains true.
5. The recheck examines only the old tracked set; because its key set is unchanged, `_tree_gone` returns `True` while D lives.

The monitor can then persist `done`/`job.exit`, or stop handling can persist `cancelled`/`job.timeout`, permitting a replacement. The same non-atomic snapshot pattern exists in `_agent_tree_has_live_pid`: it can return `False`, after which `_reconcile_orphan` can terminally reconcile the old record (`src/vibe/vibe_chat.py:745-759`).

The new tests trigger the fork **before** entering the real `_tree_gone`; they do not pause between table construction and the environment read/recheck, so they do not exercise this interleaving.

**Required correction:** use OS-enforced containment or another kernel-atomic membership mechanism for both local confirmation and orphan recovery; another ordered userspace snapshot cannot prove that no fork/exit transition was missed. Add a deterministic regression that pauses after table construction, forks and reparents D, exits C before its environment read, and only then permits confirmation. Terminal completion and replacement must remain blocked. Correct the corresponding claims in `docs/features/GH-474.md:19-21` and `docs/features/current/support-chat.md:238-241`.

## Acceptance assessment

- **Cancel/timeout leaves no job process and no contradictory completion:** **NOT VERIFIED** because the High finding permits false terminal confirmation.
- **Reject replacement while an old process is not demonstrably ended; leave foreign processes untouched:** **NOT VERIFIED** because both local confirmation and orphan recovery retain the counterexample. The supplied pidfd and living-outsider tests continue to support the ordinary foreign-process signalling path; no new foreign-process signalling defect was found.
- **Test-first and required verification evidence:** supported by the supplied records for the current Linux environment, but this does not resolve the behavioral blocker.

## Minor suggestions

- `tests/unit/test_chat.py:4357-4362`: the clear-environment regression sets `leader_exits_after_fork=False`. It verifies token argv propagation, but does not itself cover round 4’s exact leader-exit/reparenting combination; while the leader lives, PPID traversal can also discover the child. Extending this case to leader exit would strengthen the evidence.
- `docs/features/GH-474.md:198-203`: “the bwrap argument list itself is unchanged” is now inaccurate because the fix deliberately adds the token’s `--setenv` arguments. State that the remaining bwrap arguments are unchanged and that the fake-bwrap model covers the new token argument.

Verdict: CHANGES REQUIRED
