# Review Report — GH-150: `vibe-run.sh` migrated to Python

**Worktree:** `/var/log/custom/vibe-dev/worktrees/vibe-GH-150-TULpeP` (branch `feature/korbat/gh-150`, start commit `b605546`, no commits yet — change set is working-tree modifications plus untracked files)

**Reviewer method note:** Shell/git tools are denied for this reviewer role. The baseline was established independently and equivalently: the main checkout `/opt/custom/vibe-dev/workspaces/vibe` is on branch `dev` at exactly `b605546` (verified via `.git/refs/heads/dev` and the worktree's `ORIG_HEAD`/reflog), so all diffs were taken by direct file comparison against that working copy.

## Change set inspected (complete)

- Modified: `bin/vibe-run.sh`, `docs/import-manifest.json`, `scripts/setup-vibe.py`, `tests/unit/runner_support.py`, `test_install_lifecycle.py`, `test_local_git_runner.py`, `test_output_view_runner.py`, `test_questions.py`, `test_run_control.py`, `test_setup_vibe.py`, `test_vibe_paths.py`, `test_work_packages.py`, `test_worknotes_sync.py`, `test_worktrees.py`
- New: `bin/vibe_runner.py`, `bin/vibe_runner_git.py`, `bin/vibe_runner_tmux.py`, `docs/features/GH-150.md`
- Runtime state (not to be committed): `TICKET-GH-150.json` (still `in-progress`, to be updated by the coordinator after commit); `bin/__pycache__/` and `vibe-storage-locks-997/` are covered by `.gitignore`.

## Acceptance criteria

| Criterion | Result | Evidence |
|---|---|---|
| `vibe-run.sh` under 50 lines | Satisfied | New wrapper is 26 lines; resolves own dir, python3→python fallback, `exec "$PYTHON" "$RUNNER" "$@"`, exit code propagated by `exec`, missing-runner and missing-python aborts with exit 2 and the agreed "ABBRUCH: … Installation aktualisieren (Setup --update)" text. |
| All functions in Python modules | Satisfied | Full line-by-line comparison of the 2030-line baseline shell against `vibe_runner.py` (3346 lines) plus `vibe_runner_git.py`/`vibe_runner_tmux.py`. Every shell function has a Python counterpart: server lifecycle (`server_is_up`, `private_server_url/_healthy/_file_write`, `stop/start/ensure_private_server`), registry (`register_start/finish`, worktree register/get/unregister/prune), `check_hash`, `verify_run`, `final_verify`, `select_item`, `ensure_baseline`, `create_worktree` (incl. reconnect registry path), `stop_agent_group` (empty-pid fallback via Popen handle and `/proc` children, group-safe `_terminate_group` with TERM→1 s→KILL), `run_agent_in` (own session via `start_new_session`, stdin `/dev/null`, stream-filter pipeline, agent exit code with 128+n mapping, 127 on spawn failure), key-sync before/`--reset` after, tamper guard, `run_package_tests`, `gate_ok`, repair/barrier rounds with identical texts and timeout chain, `ensure_mergeable_package`, `merge_package` (dirty-note discard incl. AGENTS.md special case), `sync_work_notes`, `cleanup_worktree`, `read_state_session`, `preflight_with_assist` (action/instruction/source, assist rounds, origin wording), `external_end` + HUP/TERM/INT traps (129/143/130, only-live finish, agent stopped after logging), package loop with retries/SKIP/mark-blocked, remote-prepare/github-complete/github-merge(+conflict retry)/remote-ff-pull/local ff-merge, `report()` format identical, all exit codes (0/1/2/3, VRC passthrough) and messages preserved. |
| CLI unchanged | Satisfied | `vibe-run.sh <projektordner> [agent] [modell]`: `_setup_paths`/`_load_settings` parse argv exactly like `$1/$2/$3` with the same empty-string fallbacks to `AGENT`/`VIBE_MODEL`, the same validation regexes, and the same ABBRUCH messages/exit 2. |
| No new dependencies | Satisfied | New modules import only stdlib (`hashlib, json, os, re, shutil, signal, socket, subprocess, sys, tempfile, time, pathlib`) plus the two sibling modules; wrapper needs bash+python3, both pre-existing. |
| Ticket steps: the three named modules | Satisfied | All three exist and are wired as described. |
| No shell-logic smuggling | Satisfied | No `shell=True`, no `os.system`, no embedded old script. Argument lists everywhere; the only `bash -c` strings are the two faithful pid-writer snippets (`echo "$$" > "$1"; shift; exec "$@"`) from the baseline and the project.env sourcing bridge (`set -a; . "$1"; env -0`), which preserves `set -a` semantics by design. |
| Companion changes minimal, no weakened assertions | Satisfied | Verified per file (details below). `setup-vibe.py` is exactly +3 lines (three `PROGRAM_FILES` entries after `vibe-run.sh`, tails byte-identical, 1876→1879 lines). `runner_support.py` adds only the three modules to the test-installation copy list. All other test changes are source-pointer repoints from `vibe-run.sh` to `vibe_runner.py` with equal-or-stronger assertions; test/class inventories are identical at identical line positions in every file except the deliberately reworked `stop_agent_group` section. |
| `tests/verify-baseline.json` unchanged | Satisfied | Byte-identical to baseline (104 lines compared). |
| Manifest correctness | Satisfied | GH-150 change entry present; `files` entries updated for `bin/vibe-run.sh` (893 B wrapper), the three new modules, and `scripts/setup-vibe.py`; files table totals 79 entries, independently recounted. The manifest-scoped consistency check (`check-import-manifest.py`, supplied exit 0) also confirms no manifest-scoped file (e.g. `bin/vibe`, templates) was touched outside this change set. |
| Docs proportional and accurate | Satisfied (one wording nit, minor) | `docs/features/GH-150.md` documents outcome, ticket-scope exceptions (with the clarification question ID `qaf8ba38b247f` and GH-152 precedent), verification, and limitations; content matches the code and the supplied evidence. |

## Test adaptations — no weakened assertions, no new cases

- **`test_run_control.py`**: `StopAgentGroupFallbackTest` now loads the **real** `stop_agent_group` from `bin/vibe_runner.py` in a separate process. The three scenarios are preserved at equal strength: empty-pid race with a signal-ignoring victim in its own process group (asserts `VICTIM_ALIVE=0` plus `wait_victim_dead`, i.e. KILL escalation is required and verified), harmless no-op with no jobs (`STOP_RC=0`, `AFTER_MARKER`, process exit 0 — no self-injury), and assigned-pid normal path. The former shell-trap case was renamed, not added; the E2E trap wiring remains covered by `StopAroundStartTest` (four spawn-window delays) and the HUP/TERM/INT stop suites, which still run the real wrapper.
- **`test_output_view_runner.py`**: `RunnerWiringTextTest` repointed to `vibe_runner.py`; the filter-assignment count (≥2, before/after `register_start`), the `--session-run`-only-once binding to `with_run`, the `RUNTIME/sessions.json` wiring, and the first-call-has-no-run-id assertions are all equivalent or stronger than the shell regexes. All B11/B12 suites unchanged.
- **`test_vibe_paths.py`**: `VIBE_DATA` clean-env check now AST-parses the actual `VIBE_CLEAN_ENV` constant — stronger than the old `-u VIBE_DATA` text grep. `RunnerPathsTest` still runs the real wrapper.
- **`test_questions.py`**: prompt-hint assertions identical; the GH-58 same-line check became a whitespace-normalized window (≤200 chars) over the `QUESTION_HINT` region — same intent, adapted to the multi-line Python constant.
- **`test_work_packages.py`**: `pr_only_fallback` extraction (mark-waiting, no mark-blocked, log line) preserved against the Python function.
- **`test_worknotes_sync.py`**: mark-start ordering (after worktree-register, before copy-notes) and non-blockingness preserved (`_run_logged`/`check=False` in lieu of `|| true`).
- **`test_worktrees.py`**: cleanup-wiring and resume-fallback source checks repointed, assertions equal.
- **`test_setup_vibe.py` / `test_install_lifecycle.py`**: expected `PROGRAM_FILES` mirrors gain exactly the three modules at the same position as production; the strict "PROGRAM_FILES covers every file in bin/" and `set()`-equality assertions remain, and the copied-count arithmetic adapts via `len(PROGRAM_FILES)`.
- **`test_local_git_runner.py`**: constant rename only.

## Supplied evidence (tester-provided, not independently executed)

- `bash scripts/verify.sh full`: exit 0, `BASELINE-OK`, 2905 tests, `failed_modules=3` = the three committed baseline entries (`test_private_server`, `test_project_guide`, `test_sandbox` — bwrap namespace limitation in this container); `test_private_server` passes standalone. The baseline file still contains exactly those entries, consistent with "no baseline change".
- `python3 scripts/check-import-manifest.py`: exit 0 (79 files — count independently reproduced from the manifest).
- `verify.sh quick` and `package`: passed. Focused suites: 198/316/104/80/26 OK as listed.
- I could not execute any check myself; SHA-256 values in the manifest were not recomputed. No test result was contradicted by anything I inspected.

## Minor suggestions (non-blocking)

1. `bin/vibe_runner_tmux.py:25-53` — `current_tmux_session()` is redundant inside `run_session()` (it reads the same `VIBE_SESSION` variable that the first `or` term already covers). Harmless dead logic; behavior is identical to the shell's `${VIBE_SESSION:-vibe-$NAME}`.
2. `bin/vibe_runner_git.py:99-105` — `worktree_remove()` is defined but never called (cleanup delegates to `vibe_packages.py remote-cleanup`). Dead wrapper.
3. `docs/features/GH-150.md:51` — names `vibe_runner_git.py` among the wiring-test targets, but no test reads that file. Pure wording overstatement. (Corrected by the coordinator without changing meaning.)
4. `bin/vibe_runner.py:1447` (`repair_package_finding`) — `int(REPAIR_MAX_ROUNDS)` would raise an unhandled `ValueError` if the gates subprocess emitted a non-numeric `repair_rounds`; the shell silently proceeded in that case. Unreachable in practice because `vibe_gates.py` validates values and falls back to defaults; theoretical edge only.
5. `bin/vibe_runner.py:1216-1222` — a missing agent cwd returns 127 where the shell returned 1 for a failed `cd`; both classify as a generic retryable error, so impact is nil.

## Material evidence gaps

None blocking. Checks were not executed by the reviewer (tool restriction); all check outputs are treated as supplied and are consistent with everything independently inspected.

## Verdict summary

All acceptance criteria are supported by direct inspection of the complete change set against `b605546`; behavior preservation was verified section by section, companion changes are minimal and assertion-preserving, and no Critical, High, or Medium finding remains. The five minor suggestions are optional and do not block.

Verdict: PASS
