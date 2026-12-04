# Review Report — GH-175 ("Fix memory leak in /dev/shm", backlog AP6-A1..A4)

**Round:** 1 (first review)
**Worktree:** `/var/log/custom/vibe-dev/worktrees/vibe-GH-175-k4vz46ql`, branch `feature/korbat/gh-175`, start commit `14c3df6`, changes uncommitted.

## Change set reviewed

The shell tool was denied in this session, so no `git diff` could be run. The change set was instead established by structural comparison (function/class anchors, symbol greps, test-name/offset comparison) between the worktree and the supplied read-only start-commit copy `vibe-GH-175-k4vz46ql-baseline`, plus a full read of all new files. Result — matches the supplied scope, with two doc additions beyond the listed set:

- `bin/vibe_sandbox.py`: constants `SANDBOX_STATE_MAX_AGE_DAYS = 7` / `SANDBOX_STATE_MAX_BYTES = 512 MiB` / `STATE_DIR_RE` (lines 109–115); `state_roots`, `state_dir_candidates`, `remove_state`, `_worktree_paths`, `_live_state_paths`, `orphan_state_dirs`, `prune`, `state_usage`, `_state_entries`, `trim_state` (lines 306–523); `state_bytes` in `status()` (637); `trim_state` call in `run()` (1117–1120); `--remove-state` in `main()` (1190, 1219–1229) and module docstring. All other functions unchanged in order and position (uniform +offsets only).
- `bin/vibe_remote.py`: `_remove_sandbox_state` (456–476, ImportError-guarded, warnings-only) and `cleanup(..., remove_sandbox_state=True)` (478–532, state removal after worktree/branch/baseline). Rest additive-only.
- `bin/vibe_packages.py`: `remote-cleanup --keep-sandbox-state` (1844, 2149–2153). Rest unchanged.
- `bin/vibe_runner.py`: `cleanup_worktree` passes `--keep-sandbox-state` iff `CONTINUE_SESSION` (1537–1540); `remove_continued_sandbox_state()` (3144–3158) called in `main()`'s `finally` (3165–3167). Rest additive-only.
- `bin/vibe_permissions.py`: `sandbox_prune(dry_run)` (121–131) over `project_map().values()`.
- `bin/vibe_cli.py`: `_human_size`, `_cmd_sandbox_prune`, `cmd_sandbox` prune branch (257–293), `Sandbox-Zustand` line in `cmd_status` (624–628), per-project doctor check with cap warning (2420–2441). Rest additive-only.
- `bin/vibe`, `bin/vibe_core.py`: one help line each (`vibe sandbox prune [--dry-run]`).
- Tests: `test_sandbox.py` +20 new tests (4 fixture classes, names/order of all 69 pre-existing tests unchanged), `test_local_remote.py` +4 (2 adaptor, 2 CLI), `test_worktrees.py` +2 (`CleanupSandboxStateWiringTest`). No test removed, renamed, or weakened.
- `tests/verify-baseline.json`: exactly one new entry (`test_code_quality` under `pi-aarch64-py3.14-namespaces`, `sha256:eac96ab3…`); `min_tests` (2500) and `head_of_vibe` byte-identical to baseline.
- `docs/import-manifest.json`: new GH-175 entry listing exactly the 8 changed program files; hash/size updates validated by the supplied `quick` run (103 manifest files OK).
- Docs: new `docs/features/GH-175.md`, new `docs/known-issues.md`, plus living-doc updates in `docs/features/F7.md` (new "Lebenszyklus des Zustands (GH-175)" section, lines 121–144) and `docs/features/AP1.md` (lifecycle note, lines 124–128). These two were not in the supplied scope list but are required living-feature-doc updates and are accurate; no contradiction with AP1/F7 content.

## Satisfied criteria

**AP6-A1 (recursive state removal at package close)** — `remove_state` deletes only a direct child of an active state root whose parent resolves to `realpath(root)`; refuses the root itself, foreign paths, symlinks, and absent paths; idempotent (`False` on absence, CLI exits 0). `cleanup()` removes project and worktree state after worktree/branch/baseline; every failure path is a warning (`_remove_sandbox_state` catches `Exception`, `command_remote_cleanup` returns `EXIT_OK`, `cleanup_worktree` always returns `True`), and missing `vibe_sandbox` is tolerated via ImportError guard — close cannot fail. Keep-flag wiring: `--keep-sandbox-state` passed iff `CONTINUE_SESSION`; runner `main()` `finally` removes `state_dir(P)` for continuation runs, guarded for unset `BIN`/`P`. Non-sandbox projects: removal is a no-op when no state exists. Evidence: `test_remove_state_*` (4), `SandboxStateRemovalTest` root/foreign/idempotence cases, `RemoteAdaptorSandboxStateTest` (2), `test_remote_cleanup_*` (2, subprocess-level with isolated `VIBE_SANDBOX_ROOT`), `CleanupSandboxStateWiringTest` (2). Consistent with the user-approved option B (project-keyed shared state; continuation kept for the run, then removed), judged against that decision as instructed, not the literal AP6 wording.

**AP6-A2 (prune orphans)** — `prune`/`orphan_state_dirs` consider only direct children matching `STATE_DIR_RE` that are real directories (`follow_symlinks=False`); live set = registered projects plus all their `git worktree list --porcelain` worktrees; roots are uid-scoped (`/dev/shm/vibe-sandbox-<uid>`, `/dev/shm/vsb-<uid>`), so foreign users and non-state entries are never touched; idempotent. CLI `vibe sandbox prune [--dry-run]` prints removed/kept counts, paths, and usage; dry-run removes nothing. `start.sh` untouched as scoped. Evidence: `SandboxStatePruneTest` (3, including worktree-state protection and non-state-entry safety), `test_cli_prune_*` (2, including registered-project protection and dry-run).

**AP6-A3 (bounded tmp/cache)** — `trim_state` touches only `tmp/` and `cache/`; age cutoff 7 days, then oldest-first deletion until the combined size is ≤ 512 MiB; `data/`, `state/`, `pi/` untouched; symlinked dirs are unlinked, never traversed; unlink failures keep the entry and don't corrupt accounting. Runs in `run()` before `execvpe`, i.e. at every sandbox start including agent (`run_agent_in`), private server (`start_private_server`), and verification (`verify_run`) wrappers; `status()`/`check()`/`--print-command` do not modify state. Evidence: `SandboxStateTrimTest` (bounds pinned, age-only-removal with data/state/pi kept, cap oldest-first with 300 MiB entries, missing dirs), `test_run_trims_expired_state_before_exec`, `test_status_and_print_command_do_not_trim_state`.

**AP6-A4 (visibility)** — `state_usage` sums file sizes recursively without following symlinks, 0 for absent/link roots; `status()` exposes `state_bytes`; `vibe status` prints human-readable size; `vibe doctor` lists per-project usage and warns above the cap with a prune pointer; dashboard inherits via `sandbox_status()`. Evidence: `SandboxStateUsageTest` (2), `test_cli_status_shows_human_readable_sandbox_state_usage`, `test_doctor_lists_per_project_sandbox_usage`, `test_doctor_flags_project_sandbox_usage_above_the_cap`.

**Baseline change (legitimacy)** — follows `docs/verification-baselines.md`: single entry under the matching env, same signature demonstrated on the untouched start-commit copy, module/class/signature/comparison evidence recorded in `GH-175.md` and `known-issues.md`; `min_tests` and `head_of_vibe` untouched. The package's own pylint delta (`too-many-branches` in `vibe_sandbox.py`) is on the open exception list in `tests/unit/test_code_quality.py`, so the pre-existing signature is plausible; the unchanged signature after adding ~350 test lines is itself evidence that no new out-of-list findings were introduced.

**Supplied check results (not rerun by me, accepted as reported):** focused `test_sandbox`+`test_local_remote` 150 OK/13 skipped; `CleanupSandboxStateWiringTest` 2 OK; `verify.sh quick` exit 0 (manifest, syntax, secrets); `verify.sh full` exit 0 `BASELINE-OK`, 2945 tests, 80/84 modules green with the four known-red modules matching the four baseline entries of that env; documentation-contract + repository-hygiene 27 OK after docs finalization. The `full` exit 0 with an unchanged `test_sandbox` signature additionally implies the new tests pass in the gate environment.

**Worktree hygiene** — no temp/backup artifacts found, no `.vibe/verify-baseline` leftovers, no secrets or personal paths in the changed files; `TICKET-GH-175.json` remains uncommitted runtime state (`state: in-progress`, empty commit) for the coordinator to update after staging.

## Blockers

None.

## Suggestions (non-blocking)

1. **Symlink-refusal paths are untested.** `docs/features/GH-175.md` claims symlinks are refused by `remove_state` and skipped by `prune`; the behavior is implemented (`vibe_sandbox.py:368`, `436`, and `state_dir_candidates:343`) but no test creates a symlink case. A small test in `SandboxStateRemovalTest`/`SandboxStatePruneTest` would pin this safety property.
2. **Multi-instance prune hazard worth documenting.** State roots are keyed by uid only, so two vibe installations under the same user share roots; `vibe sandbox prune` builds the live set from the *invoking* installation's `project_map()`, so it could remove a state directory that another installation's running package still uses. Single-install deployment is the normal case and the orphan definition is documented, but a sentence in `GH-175.md` limitations (or `known-issues.md`) would make the operational boundary explicit.
3. **Doctor cap semantics.** `vibe_cli.py:2434-2441` compares total `state_bytes` (including unbounded `data/`, `state/`, `pi/`) against the tmp/cache cap and points at `vibe sandbox prune`, which cannot shrink `data/`. Factually true but potentially misleading advice; the limitation is already disclosed in `GH-175.md`. A hint distinguishing "tmp/cache über der Grenze" from "data/ gewachsen" would be kinder.
4. **`F7.md` test inventory is stale.** Line 232 still says `test_sandbox.py` has 31 tests (now 89) and the table lists only the original F7 cases; the new state-lifecycle tests are recorded only in `GH-175.md`. Updating the count or scoping the sentence to the F7 delivery would avoid confusion.
5. **`_human_size` labels.** `vibe_cli.py:257-266` divides by 1024 but labels results `KB/MB/GB` while its docstring says "dezimaler Einheit" (`KiB/MiB` would be exact). Display-only.

## Material evidence gaps

None blocking. Method note: without shell/git access I could not recompute file hashes or run checks myself; manifest hash/size correctness and all check outcomes are taken from the supplied evidence, and the change-set reconstruction relies on the supplied start-commit copy plus the scope statement — both of which were consistent with everything I could verify independently.

Verdict: PASS
