# Focused Re-Review — GH-202 (round 2)

## Delta reviewed

Commit `4fb62f8` on top of `7df9379` (full set still base `701e278`; worktree clean). Files in delta: `bin/vibe_sandbox.py`, `bin/vibe_runner.py`, `docs/features/GH-202.md`, `docs/known-issues.md`, `docs/import-manifest.json`, `tests/unit/test_sandbox.py`.

## Round-1 blocker — resolved

**Unvalidated worktree-gitdir bind source (Medium): fixed.** `git_write_dirs()` no longer consults the agent-writable `WT/.git` pointer. `_registered_worktree_git_dir()` scans `<common>/worktrees/*/gitdir` — the registration the common repo itself maintains — and returns an entry only when `realpath(dirname(registered)) == realpath(chdir or project)`; the candidate is `realpath`-checked to lie strictly under `<common>/worktrees`. I traced the bypass attempts:

1. **Foreign git dir via rewritten `WT/.git`:** closed — `WT/.git` is never read; tampering now only breaks the agent's own git operations (fail-safe: no worktree gitdir bound, index writes fail visibly).
2. **Sibling `<common>/worktrees/<other>`:** closed — selection requires the sibling's `gitdir` file to point into the agent's worktree; that file lives in the sibling's admin dir, which is not bound rw (only the agent's own `<own-id>` is), and creating new entries under `<common>/worktrees/` requires write access to that directory, which no sandbox path grants.
3. **Tampering with the agent's own `<own-id>/gitdir` file (writable):** can only cause the scan to select the agent's own already-bound admin dir (or nothing) — no new access.
4. **Symlink/realpath games:** `is_dir(follow_symlinks=False)`, `realpath` on the candidate, and the `base_real + os.sep` prefix check hold; `common` itself derives from ro `P/.git`.

The committed regression test (`test_rewritten_worktree_git_pointer_does_not_bind_a_foreign_git_dir`) reproduces the attack (rewrites `WT/.git` to a second repo), asserts no bind of the foreign `.git`/config or any foreign path, and asserts the legitimate registered gitdir plus `objects`/`refs`/`logs` remain bound — so it also proves question 2 (normal worktrees still get their gitdir; commits keep working; the two pre-existing bind tests from round 1 still pass in the 112-test focused run).

## Digest check move (question 3)

The check now runs at the top of `merge_package()` before any diff/checkout, so a tampered config blocks before the runner touches P — strictly stronger than round 1 and it directly addresses my suggestion. The missing-digest case (snapshot `""`) now logs a `HINWEIS` via `log_only` instead of failing silently; fail-open is retained but visible, which matches the suggestion's intent. Block/allow behavior is preserved and still pinned by `test_changed_git_config_blocks_the_merge` / `test_unchanged_git_config_allows_the_merge` (both in the green focused run).

## Docs and known-issues (question 4)

The two new `docs/known-issues.md` entries (nested-bwrap skip; bind-level vs inode-level read-only) and the GH-202.md limitation additions are accurate and match the code and my round-1 observations; the manifest `grund` text describes the round-2 change correctly.

## Evidence assessment

- Supplied: target regression test OK; focused `unittest tests.unit.test_sandbox tests.unit.test_local_git_runner` → OK, 112 tests, 14 skipped (111 → 112 is consistent with exactly one added test); `verify.sh quick` green.
- The delta is a narrow, localized fix touching two functions with direct unit coverage, so per the project rule the focused evidence is proportionate; no third `full` is needed for the code change. `test_run_control.py` and the rest of the suite are unchanged by this delta and were green in the authorized full run of round 1.

## Minor suggestions (non-blocking)

1. **Manifest hashes not yet validated by a green gate.** `docs/import-manifest.json` was updated with new sizes/SHA-256 for `vibe_runner.py` and `vibe_sandbox.py`, but `VERIFY_QUICK="true"` is a no-op and the focused run doesn't include `test_import_manifest`; the earlier `full` validated the pre-delta hashes only. A mismatch would fail the next unit-suite gate rather than corrupt anything, but a focused `python3 scripts/check-import-manifest.py` (or the next gate run) should confirm it before handoff.
2. No explicit negative test for the sibling-worktree variant (`<common>/worktrees/<other>`); the construction argument above closes it, but a case asserting a second registered worktree's gitdir is never bound would document the boundary.
3. Round-1 suggestion 5 (an executed post-merge-hook test) and the test-docstring nit in `test_bwrap_arguments_bind_only_the_writable_git_parts_of_a_worktree` remain unaddressed — both optional, as previously noted.

## Verdict summary

The round-1 blocker is fixed correctly and minimally, with a genuine regression test; the digest guard is now strictly earlier and its fail-open case is logged; documentation and known-issues record the limitations accurately. Focused evidence is proportionate to the narrow delta. Remaining items are suggestions only.

Verdict: PASS
