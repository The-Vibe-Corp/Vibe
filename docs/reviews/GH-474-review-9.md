# GH-474 independent review — round 9

## Scope and evidence

Reviewed the complete working-tree change set against `f8dac1b` on `feature/korbat/gh-474`: nine modified files and nine new files (`docs/features/GH-474.md` and reviews 1–8). `git status --short` showed no additional paths, and `git diff --check f8dac1b` was clean. I inspected the production changes, relevant existing and new tests, documentation, manifest, and previous reviews. I made no changes and ran no tests.

The following results are **supplied, not reproduced**: chat 132 OK, including four concurrent copies; assistant integration 14 OK with 5 skipped; sandbox 103 OK with 14 skipped; core cleanup 2 OK; Ruff formatting for 57 files; the documented test-first red history; `quick`, `full`, and `package` exit 0; and `full` reporting 4892 tests across 126/126 modules without a baseline override. Real bwrap and kernel namespace/cgroup containment remain unexercised.

## Round-8 follow-up

- The specific disappeared-before-first-stat case is now propagated as enumeration churn through `_proc_table`, `_scan_tree`, initial capture, and both confirmation loops. Initial capture retries 16 times, and the four natural/cancel/timeout/orphan regressions are present.
- The round-8 documentation finding is resolved as a wording issue: `docs/features/GH-474.md:8-35` and `docs/features/current/support-chat.md:208-269,291-306,469-489` now describe bounded userspace `/proc` confirmation, token-clearing limitations, and the absence of kernel namespace/cgroup containment.
- The initial retry bound of 16 is present at `src/vibe/vibe_chat.py:1167-1184`; the widened timeout windows and bounded temporary-directory cleanup retries are also present. No assertion weakening was found in the inspected changes.

## Blocking finding

### High — A first-stat zombie still bypasses enumeration churn and permits false terminal confirmation

**Locations:** `src/vibe/vibe_chat.py:1112-1123`, `1067-1069`, `1295-1300`, `1080-1085`, `1480-1488`; insufficient coverage at `tests/unit/test_chat.py:1813-1911`, `2376-2419`, and `6102-6469`.

`_proc_table()` marks churn only when `_proc_stat()` returns `None` and the process has disappeared. If the first stat succeeds but reports state `Z`, the entry is inserted into the table with `churn=False`. Both token-scan loops then unconditionally skip that zombie, so the pass can count as clean.

A remaining C→D→E interleaving is:

1. Token-bearing C is present in the `listdir()` names, but future D is not. Before C’s first stat, C forks D into a new session and exits. Its parent P deliberately leaves C unreaped, so C’s first stat returns `Z`, not `None`.
2. C is skipped as a zombie without setting enumeration churn; D is absent from the table. This counts as clean pass 1.
3. Pass 2 repeats the ordering with D: D forks E and exits, remaining an unreaped zombie while E is absent from the names list. D is likewise skipped without churn.
4. Two clean passes make `_tree_gone()` return `True` or `_agent_tree_has_live_pid()` return `False`, although token-bearing E remains alive.

Natural completion can therefore persist `done`/`job.exit`; cancel/timeout can persist their terminal states without ever signalling E; and orphan reconciliation can authorize a replacement while E lives.

The new tests do not exercise this variant: the subreaper helper continuously calls `waitpid(-1, WNOHANG)` at `tests/unit/test_chat.py:1905-1910`, and the enumeration hook waits for `pid_alive()` to become false at `2416-2418`. Thus C and D are reaped and their first stat returns `None`, exactly the case the new fix handles.

**Required correction:** treat a numeric listdir entry whose first stat already reports `Z` as ambiguous enumeration churn, or implement an equivalent stateful/kernel-backed membership check, and propagate it through the existing bounded fail-closed paths. Add natural-completion, cancel, timeout, and orphan regressions where C and D remain unreaped zombies across the listdir→stat transition and E stays alive.

## Acceptance assessment

- **Cancel/timeout leaves no job process and no contradictory completion:** **NOT VERIFIED**. The zombie-first-stat ordering still permits terminal completion with E alive.
- **Reject replacement while an old process is not demonstrably ended; leave foreign processes untouched:** **NOT VERIFIED** for replacement protection because local and orphan confirmation retain this counterexample. No new foreign-process signalling defect was found.
- The supplied green gates do not cover this ordering and do not resolve the blocker.

## Optional suggestions

None.

Verdict: CHANGES REQUIRED
