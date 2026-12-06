## GH-161 review 2 — follow-up to round 1

**CHANGES REQUIRED.** The supplied review bundle resolves round 1’s change-set access limitation: I reviewed the ticket text, the inventory relative to `e8da860`, and the complete supplied diff, including new files. The bundle lists 18 modified and 5 untracked files. I could not independently regenerate Git status or the diff because shell access was unavailable; this review relies on the supplied bundle. No tests were run by me.

### Acceptance criteria and scope

| Criterion | Assessment and evidence |
|---|---|
| **T-GR1** | **PASS.** The `data` role, configuration resolution, `ensure`, and agent-environment stripping are implemented in `bin/vibe_paths.py` and `bin/vibe-run.sh`. Supplied focused path, install, and setup checks pass. |
| **T-GR2** | **PASS.** Local bootstrap, seeding, idempotence, and repair of a missing bare repository/base are implemented in `bin/vibe_remote.py`. Supplied remote and runner tests cover these behaviors. |
| **T-GR3** | **PASS.** Local close publishes to the bare base and fast-forwards the integration checkout; GitHub delegates to the existing helpers. Supplied focused results include 65 passing GitHub runner tests and the local runner end-to-end test. |
| **T-GR4** | **Overridden by Amendments 1–2.** No opt-in flag or product migration command was added; the feature documentation provides manual migration steps. |
| **T-GR5** | **NOT VERIFIED.** Fresh baseline extraction excludes `.vibe` at any path depth and the supplied tests cover tracked `.vibe`, safety checks, writability, and cleanup. However, reconnect can reuse a symlinked baseline without validating it; see blocker 2. |
| **T-GR6** | **Excluded by Amendment 3.** The implementation documents the exclusion. |
| **T-GR7** | **PASS.** Feature and living documentation were updated, and the supplied quick, package, focused, and full-gate results provide verification evidence. |

Amendments 1–3 are supported by the implementation and `docs/features/GH-161.md`: there is no opt-in switch, no migration command, and no T-GR6 hardening.

### Round 1 findings resolved

The fixes address the prior push-URL redirection, tracked `.vibe` extraction, baseline target deletion, raw Git diagnostics, and rollback-documentation blockers. In particular, `create_baseline` rejects symlink and existing targets and stages before replacement; `.vibe` filtering is component-based; and rollback now explains that removing `origin` alone re-enables bootstrap. The supplied bundle also resolves the prior review-scope gap with the full ticket, inventory, and diff.

The load-robustness changes do not appear to weaken valid checks: the timeout values were increased while assertions remain unchanged in the diff; process-group teardown and bounded cleanup retry improve test cleanup; baseline reuse supports reconnect.

### Blockers

1. **High — URL rewrite guard does not match Git’s literal-prefix rewrite semantics.**
   **Location:** `bin/vibe_remote.py:108–120`
   **Impact:** The guard recognizes only an equal path or a directory-boundary prefix (`bare_real.startswith(candidate + os.sep)`). Git’s `url.*.insteadOf` and `pushInsteadOf` matching is textual prefix matching, not path-component matching. For example, a rewrite prefix equal to the managed bare path with its final `.git` removed is a textual prefix of the path passed to `git push`, but fails the guard’s separator check. Git can therefore rewrite a supposedly direct local operation to a foreign destination, leaving the local no-network guarantee unmet.
   **Required fix:** Check rewrites according to Git’s actual textual-prefix matching against the exact outgoing bare-path URL, without imposing a path-boundary condition. Add regression coverage for both rewrite settings with a prefix that ends mid-component (such as immediately before `.git`) and assert that local fetch/push fails closed without contacting the rewritten destination.

2. **Medium — Reconnect can accept a symlink as the baseline.**
   **Location:** `bin/vibe-run.sh:523–533`
   **Impact:** `ensure_baseline` tests `-d` before checking `-L`. A symlink to a directory passes `-d`, so reconnect reuses its contents and bypasses `create_baseline`’s symlink rejection and `.vibe` filtering. This can violate the baseline-content criterion and pass an unintended writable directory to the agent or verification.
   **Required fix:** Reject symlinks before the directory-reuse check; fail closed or safely recreate the baseline through the validated baseline command. Do not follow a symlink or expose it as a writable baseline. Add a reconnect regression test with a symlinked `<WT>-baseline`.

### Verification evidence

The check output is **supplied**, not independently reproduced: `quick` and `package` exited 0; the final `full` result is reported as exit 0 with `tests=2902`, `failed_modules=3`, `baseline_ok=1`, and the three failing modules identified as committed baseline failures with no baseline edit. Supplied focused results include 55 passing `test_local_remote` tests, 2 passing `test_local_git_runner` tests, and passing path and GitHub checks. Not running tests myself is not a finding. The supplied tests do not cover the remaining rewrite-prefix or reconnect-symlink cases.

Verdict: CHANGES REQUIRED
