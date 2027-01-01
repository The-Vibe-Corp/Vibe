# GH-474 independent review — round 7

## Scope and evidence

Reviewed the complete working-tree change set against `f8dac1b` on `feature/korbat/gh-474`: seven modified files and seven new files (`docs/features/GH-474.md` plus reviews 1–6). `git status --short` showed no additional paths, and `git diff --check f8dac1b` was clean. I inspected the production changes, round-6 regressions, documentation, manifest, and previous reviews. I made no changes and ran no tests.

The following results are **supplied, not reproduced**: chat 124 OK, including four concurrent copies; assistant integration 14 OK with 5 skipped; sandbox 103 OK with 14 skipped; core cleanup 2 OK; Ruff formatting for 57 files; documented test-first red runs; `quick`, `full`, and `package` exit 0; and `full` reporting 4884 tests across 126/126 modules without a baseline override. Real bwrap and a kernel namespace/cgroup backend remain unverified under the supplied environment constraints.

## Round-6 follow-up

The new post-environ liveness check, suspicious-vanish churn marking, six-attempt bounds, and fail-closed returns are present. The reported case where the vanished process has PPID 0/1, the current process, or a captured PID now invalidates the pass. Two C→D→E regressions were added.

### High — Clean-pass confirmation still fails open for a vanished process with another live parent

**Locations:** `src/vibe/vibe_chat.py:991-1009`, `1273-1292`, `1079-1088`, `1452-1466`; terminal callers at `745-758` and `2031-2052`.

`_vanish_is_suspicious()` returns `False` whenever the snapshot PPID is another PID present in `table`, even when that parent is live, non-captured, and outside the job. Consequently, the new heuristic does not establish atomic membership.

A remaining two-pass counterexample is:

1. Job descendant C has already been reparented to a live external subreaper P. P is visible in `/proc`, but is not PID 1 in the scanner’s namespace, the scanner itself, or a captured PID.
2. During the first token scan, C forks D and exits before its environ/post-liveness read. D is absent from that table. C’s disappearance is classified as non-suspicious solely because P remains in the table, so the pass can count as clean.
3. During the next/final pass, D likewise forks E and exits while its environ is being read. E is absent from that table and D’s disappearance is again non-suspicious.
4. Two clean passes return `True` from `_tree_gone` or `False` from `_agent_tree_has_live_pid`, although token-bearing E remains alive. This can authorize terminal completion, orphan reconciliation, and a replacement job.

An external subreaper is sufficient; no namespace creation is required for this counterexample. A stale snapshot containing a zombie parent is another case not handled by the current “parent in table” test.

**Required correction:** do not authorize terminal confirmation from these heuristic clean passes without OS-enforced membership. Where no such backend exists, keep the real-PID job blocking rather than claiming the tree is gone. Add the external-subreaper C→D→E ordering for both local confirmation and orphan recovery.

Under the supplied constraints, pidfd provides atomic signalling but not atomic membership enumeration; writable cgroup containment and PID namespaces are unavailable. `PR_SET_CHILD_SUBREAPER` may be usable without namespaces, but alone it is not an atomic membership/kill mechanism and does not solve fresh-process orphan recovery. No specific deployable kernel-atomic backend is established by the supplied evidence; that limitation does not make fail-open terminal confirmation acceptable.

### Medium — The new regressions do not exercise the required second *clean* pass or stop paths

**Locations:** `tests/unit/test_chat.py:2090-2136`, `4840-4868`, `5100-5177`, `5224-5315`; counter resets at `src/vibe/vibe_chat.py:1083-1085` and `1458-1460`.

The chained hook pauses the first encounters with C and D. C’s suspicious disappearance now sets `scan_churn` and resets `clean_passes`; therefore D’s pause occurs after that reset, not with `clean_passes == 1` as in round 6’s final-pass counterexample. The tests also cover natural local confirmation and orphan reconciliation only. The cancel/timeout tests still use the older single-fork helper.

**Impact:** the supplied green tests do not verify the precise second-consecutive-clean-pass condition or the required cancel/timeout D→E behavior.

**Required correction:** gate the D→E hook explicitly on one completed clean pass, then pause D in the next pass. Cover natural completion, cancel, timeout, and orphan reconciliation, wait for the paused scan to finish, and assert that terminal finalization and replacement remain blocked while E lives.

### Medium — Absolute documentation claims were not corrected

**Locations:** `docs/features/GH-474.md:19-21`; `docs/features/current/support-chat.md:238-246`, `461-466`.

The feature document still says a fork/exit “cannot be missed.” The living document says confirmation “never yields a false terminal state,” “proves the whole tree gone,” and that such a fork/exit “is caught.” These are stronger than the implemented bounded heuristic and contradict the requested documentation correction.

**Required correction:** remove the absolute guarantees and describe the actual bounded churn behavior and remaining membership-confirmation limitation, aligned with the High-finding correction.

## Acceptance assessment

- **Cancel/timeout leaves no job process and no contradictory completion:** **NOT VERIFIED** because false clean-pass confirmation remains possible and the required stop-side final-pass regressions are absent.
- **Reject replacement while an old process is not demonstrably ended; leave foreign processes untouched:** **NOT VERIFIED** for replacement protection because local and orphan confirmation retain the counterexample. The supplied pidfd and living-outsider tests continue to support the ordinary foreign-process signalling path; no new foreign-process signalling defect was found.
- **Test-first and required verification evidence:** the supplied records support the executed suites and gates, but do not resolve the behavioral and round-6 evidence findings above.

## Optional suggestions

None.

Verdict: CHANGES REQUIRED
