## GH-161 review 3 — follow-up to round 2

Reviewed the supplied ticket and the complete change bundle against `e8da860`: 18 modified and 6 untracked files in the supplied inventory, with the full diff in `diff.patch`. The current Git status/stat output is consistent with that inventory. No files were modified and no tests were run by me.

### Round 2 blockers resolved

1. **Literal URL-rewrite prefix guard — resolved.** `bin/vibe_remote.py:108–129` checks textual prefixes against both the configured bare path and its real path, for both raw rewrite values and `file://`-stripped values. It does not impose a path-boundary condition. The `insteadOf` and `pushInsteadOf` regression cases use a prefix ending before `.git` and assert delivery fails closed without the branch appearing in either repository (`tests/unit/test_local_remote.py:519–531`).

2. **Symlinked baseline on reconnect — resolved.** `bin/vibe-run.sh:522–530` checks `-L` first and removes the link itself with `rm -f`; it then recreates the baseline using `PACKAGE_BASE`. The reconnect path restores the registered `base_commit` before calling this function (`bin/vibe-run.sh:571–583`). The end-to-end test checks the symlink is replaced, the payload remains intact, and the agent sees a usable baseline (`tests/unit/test_local_git_runner.py:97–141`).

**T-GR5: PASS.** The reconnect fix now complements the existing committed-tree extraction and `.vibe` exclusion. The supplied tests cover tracked `.vibe`, safe target handling, and the symlinked reconnect case (`tests/unit/test_local_remote.py:347–393`; `tests/unit/test_local_git_runner.py:97–141`).

### Previous findings and regression checks

The round-1 fixes remain supported by the inspected implementation and tests: pushes use the managed bare path rather than `origin`’s push URL (`bin/vibe_remote.py:533–546`; `tests/unit/test_local_remote.py:544–565`); baseline creation excludes tracked `.vibe` and rejects existing or symlink targets (`bin/vibe_remote.py:317–388`); failed Git operations return user-facing messages while details go to stderr (`tests/unit/test_local_remote.py:567–585, 820–832`); and rollback documentation explains that removing `origin` alone re-enables bootstrap (`docs/features/GH-161.md:128–140`).

The GitHub adaptor still delegates to the existing helpers (`bin/vibe_remote.py:625–654`); the supplied GitHub regression run reports 65 passing tests. Amendments 1–3 remain consistent with the ticket and feature documentation (`docs/features/GH-161.md:54–72`).

### Verification evidence

The final verification results are **supplied**, not independently reproduced: `full` exit 0 (`tests=2905`, `failed_modules=3`, `baseline_ok=1`), with the three failures reported as committed baseline modules and no baseline edit; `quick` and `package` exit 0; focused results include 57 remote tests and 3 local-runner tests passing. The inspected assertions exercise both new blocker fixes. The reported load-robustness changes increase time bounds without changing assertions and improve process cleanup; they do not appear to weaken checks.

No new correctness, scope, or verification blocker was found. No optional suggestions.

Verdict: PASS
