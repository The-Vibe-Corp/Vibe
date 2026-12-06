# Review Report — GH-203 "Lock-Lebensdauer begrenzen" (Round 1)

**Reviewed change set:** branch `feature/korbat/gh-203` vs. start commit `478a514a` — 10 modified files (`bin/vibe`, `bin/vibe_cli.py`, `bin/vibe_core.py`, `bin/vibe_storage.py`, `docs/baseline.md`, `docs/features/V-005.md`, `docs/import-manifest.json`, `docs/known-issues.md`, `tests/unit/test_architecture_refactor.py`, `tests/unit/test_storage.py`) plus new `docs/features/GH-203.md`. Matches the declared scope; `git status --short` shows no further untracked files and no lock artifacts in the worktree. All checks cited below are **supplied evidence** (I am a read-only reviewer and did not rerun them); everything else is my own static inspection.

## Satisfied criteria (grouped by evidence)

**Lock directory (AP9-T6: "Lock-Ordner liegt nicht im Arbeitsbaum"):** `lock_dir()` (`bin/vibe_storage.py:257-269`) returns a non-empty `VIBE_STORAGE_LOCK_DIR` verbatim, else `<base>/vibe-storage-locks-<uid>` with base chosen by `_lock_base()`/`_usable_lock_base()` (`:231-254`) in the contract order — `XDG_RUNTIME_DIR` (absolute, existing, writable), `/run/user/<uid>`, `/dev/shm`, `/tmp`, last resort `tempfile.gettempdir()`. `TMPDIR` is consulted only after all central candidates fail, so a worktree-local `TMPDIR` cannot place the folder in the tree. Evidence: 6 `LockDirectoryTest` cases (override verbatim, relative/unusable XDG skipped, `/dev/shm` fallback, explicit TMPDIR-worktree rejection) plus the supplied spot-check (`TMPDIR`→fake worktree yields `/dev/shm/vibe-storage-locks-997`) and my direct observation of a clean worktree.

**Pruning (AP9-T6: "Laufende Writer werden nie unterbrochen"):** `prune_locks()` (`bin/vibe_storage.py:272-351`) considers only regular `*.lock` entries (lstat + `S_ISREG`), marks too-new files `skipped`, iterates `sorted(names)` so all three lists are sorted, returns an empty result for a missing directory, marks files `skipped` when `fcntl` is missing, appends to `kept` (never unlinks) when `flock(LOCK_EX|LOCK_NB)` fails, re-checks dev/inode between the opened fd and the path before `os.unlink`, and deletes nothing in dry-run. Evidence: 9 `LockPruneTest` cases including a **real second-thread flock holder** (`_hold_lock`, test_storage.py:92-103) proving a held lock survives `max_age=0` pruning, plus symlink, non-lock-file, and missing-dir cases; supplied spot-check confirms CLI-level behavior.

**Writer safety in `locked()` (`bin/vibe_storage.py:385-436`):** after `flock`, the path inode is compared against `os.fstat(fd)`; on mismatch (pruned/replaced while waiting) the lock is released, the fd closed, and the file reopened — bounded to 8 attempts, then documented best-effort. Failure semantics are unchanged: open failure → `yield False`, flock failure → `yield False`, no-`fcntl` branch still opens/closes without locking. The race pruner-vs-writer is closed on both sides (pruner cannot unlink a held lock; a writer that flocked a since-unlinked inode detects it via the re-check). Existing `test_concurrent_saving_allows_exactly_one_writer` still passes (supplied 51/51 OK).

**CLI:** `cmd_storage`/`_cmd_storage_prune_locks` (`bin/vibe_cli.py:338-378`) dispatch correctly — `main()` passes `r` = args after the command word (`vibe_cli.py:3037`, `:3079`), matching the existing convention (`run`, `sessions`). Default 3600 s, `--older-than 0` = all unheld, `--dry-run` deletes nothing, unknown subcommand/argument/bad value → `sys.exit(USAGE)` (non-zero), directory is printed. Usage text added in both `bin/vibe` and `bin/vibe_core.py`. Evidence: 4 `LockPruneCliTest` subprocess tests (supplied green).

**Docs / manifest / count:** `docs/features/V-005.md` documents the new order, override, prune command, tmpfs lifetime, and the per-namespace boundary; `docs/baseline.md` gained the `vibe storage` row; `docs/import-manifest.json` follows the established bin-only convention (analog GH-201/GH-202) with updated sizes/SHA-256 for exactly the four changed bin files; manifest check green (supplied: 103 files OK). The 41→42 change in `test_architecture_refactor.py:228` is correct: the parser derives the count from the real dispatch table (`:91-113`) and one entry (`storage`) was added; the first full run catching the stale count confirms the check is live. No unrelated changes anywhere in the diff.

**Cross-sandbox reasoning (ticket "Weitere Hinweise"):** sound, and no bwrap bind is required. The sandbox sets `XDG_DATA/CACHE/STATE_HOME` and `TMPDIR` but no `XDG_RUNTIME_DIR` (`bin/vibe_sandbox.py:1190-1207`); inside bwrap, `/run/user` and `/tmp` are read-only, so the sandbox lands on its private `/dev/shm` while the host uses host `/dev/shm` — per-namespace both before (TMPDIR was already sandbox-local) and after, so no sharing regression. I verified the only rw-shared storage area: question create writes `q<id>.json` (`vibe_questions.py:142-147`) and answer writes `q<id>.answer.json` (`:267-272`) — distinct real paths, distinct lock keys. `.vibe` is read-only in the sandbox (AP9 §2). The limitation is documented in `GH-203.md` §Host/sandbox boundary and V-005.md with a forward-looking caveat; acceptable for a Low-priority AP9-T6 item.

**Check assessment and `full` exit 7:** quick/package gate green (supplied). The runner gate `VERIFY_FULL="bash scripts/verify.sh package"` is pre-existing quick-only (`.vibe/project.env:10-12`) and was not altered by this package. The authorized `full` run's account is internally consistent with the tree: I confirmed `tests/verify-baseline.json` baselines exactly the four known-rot modules and has **no** `test_settings` entry. The sole remaining non-baselined failure is a documented one-second models-cache timestamp flake in a module GH-203 does not touch (`test_settings.py:225` sets `VIBE_STORAGE_LOCK_DIR` explicitly), green 3/3 in isolation and as a whole module, recorded in `docs/known-issues.md` with observation/impact/evidence/next-step and explicitly without a baseline entry. Both GH-203-caused regressions from the first run are fixed in the tree. A third `full` run is not authorized and would repeat on unchanged inputs. I judge this evidence sufficient; exit 7 does not block.

## Blockers

None.

## Minor suggestions (non-blocking)

1. **Dry-run preview ignores held-lock state** — `bin/vibe_storage.py:308-310`: in `dry_run`, age-eligible files are appended to `removed` before the flock probe, so the preview can list a currently-held lock as "would remove" although a real run would keep it. Suggestion: run the non-blocking flock probe (and inode check) also in dry-run, or state in the CLI output that the preview is age-only.
2. **Unopenable files vanish from the report** — `bin/vibe_storage.py:314-317`: if `os.open(path, O_RDWR)` fails, the file appears in none of `removed`/`kept`/`skipped`, so the CLI count line can undercount. Rare in practice (lock dir is 0700, same uid); a `skipped` entry would keep the report complete.
3. **New `locked()` retry path untested** — no test forces the inode-mismatch branch (reopen/retry, 8-attempt cap). A deterministic case (mock `os.stat`/`os.fstat` to report a mismatching inode once, assert reopen) would cover the new hardening; existing concurrency coverage remains intact.
4. **Doc miscount** — `docs/features/GH-203.md:58` says "18 new cases"; the actual additions are 19 (6 LockDirectoryTest + 9 LockPruneTest + 4 LockPruneCliTest; 32 → 51). Wording-only correction.

## Criteria verdicts

| Criterion | Verdict |
|---|---|
| Lock dir default/override/fallback order | PASS |
| `prune_locks` semantics (incl. held-lock safety, inode re-check, dry-run) | PASS |
| `locked()` re-check/retry, unchanged best-effort semantics | PASS |
| CLI `vibe storage prune-locks` (flags, default, 0, non-zero on unknown, prints dir) | PASS |
| Living docs, import manifest, baseline inventory consistent | PASS |
| AP9-T6: worktree does not grow / no lock dir in working tree | PASS |
| AP9-T6: running writers never interrupted | PASS |
| AP9-T6: `VIBE_STORAGE_LOCK_DIR` tests stay green | PASS (supplied) |
| `full` exit 7 acceptability | PASS (documented unrelated flake; runner gate quick-only and green) |

Verdict: PASS
