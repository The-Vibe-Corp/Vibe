# Review Report — GH-202 (round 1)

## Change set reviewed

- Base `701e278`, commits `0d64876` and `7df9379` (branch `feature/korbat/gh-202`), worktree clean (`git status --short` empty — no untracked files).
- Files: `bin/vibe_sandbox.py`, `bin/vibe_runner.py`, `bin/vibe_runner_git.py`, `docs/features/GH-202.md`, `docs/features/current/security-sandbox.md`, `docs/features/current/runner.md`, `docs/import-manifest.json`, `tests/unit/test_sandbox.py`, `tests/unit/test_local_git_runner.py`, `tests/unit/test_run_control.py`. Matches the assigned scope exactly.
- Supplied evidence (not rerun by me): focused `unittest tests.unit.test_sandbox tests.unit.test_local_git_runner` → 111 tests, OK, 14 skipped; authorized `verify.sh full` → exit 0, `BASELINE-OK` with 4 failed modules. I verified plausibility: `tests/verify-baseline.json` at the base commit already lists exactly those four modules for env `pi-aarch64-py3.14-namespaces`, and the change set does not touch the baseline files — so the signature-based `BASELINE-OK` did not absorb any new failure. The manifest hashes for the three changed binaries are validated by `test_import_manifest.py` inside the full run.

## Acceptance criteria

**AP9-T1 — supported.** `--project-read-only` exists (CLI + `status()`/`bwrap_argv()`/`run()` params). `status()` drops P both from the F3 default and from an explicit `permissions.json` entry (filter at `vibe_sandbox.py:695-696` runs on the merged list). `start_private_server()` (`vibe_runner.py:575`) and `run_agent_in()` (`:1196`) set it; P stays the positional (pinned by `test_server_sandbox_makes_the_project_read_only`). Package-test and agent sandboxes bind no rw path containing P, so EROFS/clean-P follows mechanically from the asserted bind lists; the direct runtime checks exist in `test_real_sandbox_keeps_the_project_read_only_and_allows_worktree_commits` but are skipped in this nested environment (documented limitation, skip marker pre-existing AP6 pattern). State mapping unchanged: `state_dir` equality asserted.

**AP9-T2 — supported, with one defect in the new binding logic (blocker below).** `git_write_dirs()` binds only `<common>/{objects,refs,logs}` plus the linked worktree gitdir; `config`/`hooks`/`info` are not bound (ro via the root bind). All runner git calls go through `vibe_runner_git` (no raw `"git"` invocations remain in `vibe_runner.py`) and carry `-c core.hooksPath=/dev/null -c core.fsmonitor=false`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`. The digest is snapshotted in both `create_worktree()` paths (`:1100`, `:1125`) and checked in `merge_package()` before `merge_ff_only` (`:1561`); `test_changed_git_config_blocks_the_merge` proves the block, `test_unchanged_git_config_allows_the_merge` proves the merge still runs. Coverage for commits from WT is complete (objects/refs/logs in common; index/HEAD/COMMIT_EDITMSG/worktree logs in the worktree gitdir); commit-heavy extras (`packed-refs`, `FETCH_HEAD`, gc.log) fail harmlessly with warnings. The "prepared post-merge hook is not executed" acceptance is covered only mechanistically (hooksPath asserted on every runner git call), not by an executed-hook test — evidence limitation, see suggestions.

**AP9-T3 — no regression.** Baseline `--write-dir` in `start_private_server()` (`:566-567`) and `ensure_baseline()` → `stop_private_server()` (`:1013-1014`) are pre-existing and untouched by the diff; the baseline/stale-bind tests remain and pass in the focused run.

**AP9-T4 — supported.** `run_package_tests()` → `verify_run(WT, …)`: P is not passed as a write dir and the flag removes it from defaults, so test code in WT cannot write P. `final_verify()` → `verify_run(P, …)`: P stays writable via the explicit `--write-dir directory` (extra write dirs are handled separately from the status filter in `bwrap_argv`, so the flag does not defeat it). Both directions are pinned by `VerifyRunSandboxWiringTest`.

## Blocker

**[Medium] Unvalidated worktree-gitdir bind source — agent can get arbitrary host git dirs bound read-write.**
- Location: `bin/vibe_sandbox.py:584-606` (`git_write_dirs`), used by `bwrap_argv()` at `:1038`.
- Impact: `chdir` is the package worktree, which is fully agent-writable, and its `.git` pointer file is plain agent-controlled state that persists across reconnect. An agent can rewrite `WT/.git` to `gitdir: <any valid host git dir>` (reads are unrestricted, so other projects and sibling packages' `P/.git/worktrees/<name>` are discoverable). On the next sandbox construction in the same package (reconnect `run_agent_in`, `verify_run(WT)` package tests), `git rev-parse --git-dir` resolves that target, the only check is `!= common`, and the whole foreign git dir — including its `config` and `hooks` — is bound rw. This reintroduces exactly the access AP9-T2 removes for P, for arbitrary repositories/cross-package targets, and no acceptance test covers it.
- Required fix: do not trust the resolved path. Bind only the gitdir that the common repo itself registers for `realpath(chdir)` — e.g. derive it from `git -C <common> worktree list --porcelain` (match `worktree <path>` → its `gitdir` line), or at minimum require `worktree_git_dir` to be inside `<common>/worktrees`. Add a test that repoints `WT/.git` to a second repo and asserts that path is not bound.

## Minor suggestions (non-blocking)

1. The digest guard fails open: if the snapshot or current value is `""` (rev-parse failure, missing config), the check is skipped silently (`vibe_runner.py:1561`). Consider failing closed or logging when the snapshot is unavailable.
2. In `merge_package()`, the digest check runs after the discard `git.checkout_head_file` loop; moving it to the top would also cover the checkout (hooks are already neutralized, so this is hardening order, not an open hole).
3. The reconnect path re-snapshots the digest, whitewashing changes made before reconnect; safe today because the sandbox keeps `config` ro, but worth a comment.
4. `test_bwrap_arguments_bind_only_the_writable_git_parts_of_a_worktree` (test_sandbox.py:299) runs without `project_read_only`, where the P bind makes `config`/`hooks`/`info` writable — the docstring's "bleiben … ro" overclaims for that scenario; passing `project_read_only=True` would make the test match its docstring.
5. No executed-hook test for the "prepared post-merge hook not executed" acceptance; the argv pin in `RunnerGitHardeningTest` is a reasonable mechanistic equivalent, but an integration case would close the gap.
6. Record the nested-environment skip of the real-bwrap acceptance tests in `docs/known-issues.md` (currently only in GH-202.md limitations).
7. Informational: bind-level read-only is not inode-level. An agent can hardlink an existing P file (e.g. `P/README.md`, `P/.git/config`) into the writable worktree and modify the content through the hardlink (same uid; `fs.protected_hardlinks` does not block own files). The mount-level acceptance criteria still hold (`touch P/x` → EROFS; no new files in P), and hook execution/config influence on the merge remain blocked (`hooksPath=/dev/null`, digest check), but the docs' "P is no longer writable" claim is mount-level only. This is a pre-existing systemic property of the sandbox (auth.json, `P/.vibe` are equally affected), not introduced here — suggest a known-issues entry rather than a code change in this package.

## Verdict summary

The change set correctly implements AP9-T1, T3 and T4, and AP9-T2's stated mitigations (ro config/hooks/info, hardened runner git, digest-gated merge) with solid wiring tests and an unchanged, consistent verification baseline. The one remaining defect is the unvalidated worktree-gitdir bind source in the new `git_write_dirs()` logic, which can bind agent-chosen foreign git directories read-write at the next sandbox start.

Verdict: CHANGES REQUIRED
