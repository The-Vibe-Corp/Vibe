# GH-474 independent review — round 6

## Scope and evidence

Reviewed the complete working-tree change set against `f8dac1b` on `feature/korbat/gh-474`: seven modified files and six new files (`docs/features/GH-474.md` and reviews 1–5). `git status --short` showed no additional paths, and `git diff --check f8dac1b` is clean. I inspected the production changes, relevant process-tree tests, documentation, manifest, and previous reviews. I made no changes and ran no tests.

The following results are **supplied, not reproduced**: 122 chat tests passing, including four concurrent copies; assistant/sandbox/core-cleanup and Ruff checks; the documented test-first red runs; and `quick`, `full`, and `package` exiting 0. The supplied `full` result reports 4882 tests across 126/126 modules with no baseline override. Real bwrap remains unexercised because user namespaces are unavailable; the clear-environment fake-bwrap model is the supplied sandbox evidence.

## Round-5 blocker follow-up

### High — Two clean `/proc` passes still permit false completion and orphan recovery

**Locations:** `src/vibe/vibe_chat.py:937-967`, `996-1032`, `1123-1225`, `1355-1397`, `1875-1982`; insufficient ordering coverage at `tests/unit/test_chat.py:2035-2055`, `4793-4885`, and `4898-5006`.

The round-5 blocker is **still open**. Two consecutive clean userspace scans handle the tested first-pass C→D transition, but merely move the same non-atomic window to the second/final pass:

1. After the first clean pass, `clean_passes == 1`.
2. The second `_proc_table()` snapshot contains token-bearing D but not its future child E.
3. Before D’s environment is read, D forks E into a new session and exits. E inherits the token but is absent from that table.
4. D’s stat/environ read now returns `"none"` through the disappearance paths at `src/vibe/vibe_chat.py:944-960`; no PID is added.
5. The tracked-PID recheck remains clean and the PID key set is unchanged. `_tree_gone` increments `clean_passes` to two and returns `True` at `src/vibe/vibe_chat.py:1391-1396`, although E is alive.

The monitor can consequently persist `done`/`job.exit` through `src/vibe/vibe_chat.py:1961-1982`; the same confirmation also governs cancel/timeout finalization. In orphan recovery, the equivalent second-pass transition makes `_agent_tree_has_live_pid` return `False` at `src/vibe/vibe_chat.py:1027-1031`, after which `_reconcile_orphan` can persist terminal `error`/`job.failed` at `src/vibe/vibe_chat.py:745-758`. Either path can authorize a replacement while the old descendant E remains alive.

The new tests do not cover this ordering. `pause_environ_token_on_fork` pauses only the **first** encounter with C (`tests/unit/test_chat.py:2039-2055`), and both new regressions exercise only C→D. They do not pause D during the second clean pass and fork E.

**Impact:** terminal completion or orphan reconciliation can be reported with a live job descendant, permitting concurrent old and new jobs. Both acceptance criteria remain violated.

**Required correction:** implement the OS-enforced containment or kernel-atomic membership mechanism requested in round 5 for both local confirmation and orphan recovery. Increasing the number of ordered `/proc` passes cannot prove that no fork/exit transition was missed. Add deterministic second/final-pass D→E regressions for local completion/stop and orphan reconciliation, asserting that terminal completion and replacement remain blocked while E lives. Correct the corresponding “cannot be missed” claims in `docs/features/GH-474.md:19-21` and `docs/features/current/support-chat.md:238-241,462-463`.

## Other round-5 follow-up

The strengthened clear-environment leader-exit/reparenting regression is present at `tests/unit/test_chat.py:5019-5150`, and the bwrap documentation now correctly describes the remaining arguments as unchanged apart from the deliberate token `--setenv` propagation (`docs/features/GH-474.md:203-209`). These improvements do not resolve the confirmation race above.

## Acceptance assessment

- **Cancel/timeout leaves no job process and no contradictory completion:** **NOT VERIFIED** because the final-pass counterexample permits false terminal confirmation.
- **Reject replacement while an old process is not demonstrably ended; leave foreign processes untouched:** **NOT VERIFIED** because both local confirmation and orphan recovery retain the counterexample. The supplied pidfd and living-outsider tests continue to support the ordinary foreign-process signalling path; no new foreign-process signalling defect was found.
- **Test-first and required verification evidence:** supported by the supplied records for the current Linux environment, but this does not resolve the behavioral blocker. Real bwrap remains unverified as disclosed.

## Minor suggestions

None beyond the required test and documentation corrections included in the blocking finding.

Verdict: CHANGES REQUIRED
