# Independent review report — GH-369 ("Check again" does not detect post-installations), round 2

## Scope and method

- Reviewed the final, uncommitted worktree state of `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-B6-1m69_d10` by reading the changed files in full (backend, frontend, tests, docs, manifest). `TICKET-GH-369.json` was left out of scope as runtime state, and nothing under `/home/nutzer/projects/vibe` was read.
- **Limitation of this session:** no shell/execution tool is available to me here, so I could not run `bash scripts/verify.sh quick`, focused test modules, pylint or `check-import-manifest.py`, and I could not obtain a `git diff` against `ed244ec` (the worktree `.git` points into the protected integration checkout, and no git operations were allowed). Everything below is a static review of the final file state; test counts were cross-checked against the test sources, not by execution.

## Ticket acceptance

1. **Check again reports the same state as `vibe doctor` in a fresh terminal, without a dashboard restart.** Implemented: `doctor_fresh()` runs `bash -lc` with `source ~/.bashrc` and `python -m vibe.vibe_cli doctor --json` using `sys.executable` and `PYTHONPATH` pointing at the running source (`src/vibe/vibe_cli.py:2523-2567`); `GET /api/doctor` and the setup systemcheck probe both use it (`src/vibe/vibe_web.py:2141`, `src/vibe/vibe_setup.py:247`). Proven by a real short-lived-shell test that installs a package and a PATH tool after process start (`tests/unit/test_setup_systemcheck.py:677-757`). Met.
2. **Step counter updates immediately.** The re-check button awaits `loadSystemcheck()` and then `syncOnce()` (`bin/web/nova-setup.js:2847-2853`); sync re-runs the detection server-side and re-renders `done/total`. Proven by the browser test asserting the counter moves to "1 von 6" (`tests/browser/test_setup_security_ui.py:631-664`) and the unit test of the probe transition (`tests/unit/test_setup_systemcheck.py:810-832`). Met.
3. **The UI explicitly says a restart is needed (`vibe ui stop`/`vibe ui start`).** Banner is driven by `restart_required` (`bin/web/nova-setup.js:2839-2843`), step code `systemcheck_restart` carries the hint (`src/vibe/vibe_setup.py:264-270`), DE/EN translations exist (`bin/web/nova-setup.js:4583-4584, 4731`). Met.
4. **Tests, docs, manifest.** Present: 28 + 38 + 19 tests in the three changed test files (I counted the test methods; they match the recorded runs), `docs/features/GH-369.md`, updated living docs and a manifest work-package entry. Met as far as statically verifiable.

## Round-1 items

The original round-1 report file does not exist in the worktree (`docs/reviews/` contains no GH-369 report), so I verified what the coordinator's reconstruction allows:

- **F1 (verification evidence in `GH-369.md`)** — addressed: `docs/features/GH-369.md:65-109` records the focused runs, both full runs including the exit-7 diagnosis, the RED run, and the manifest check. The recorded test counts that I can check against the test sources (28/38/55/37/19/24, sum 201) are consistent.
- **F2 (`ui-shell.md` section)** — addressed: `docs/features/current/ui-shell.md:119-125`.
- **F3 (`baseline.md`)** — addressed: `docs/baseline.md:232` now documents the object shape `{entries, fresh, restart_required}` and the fresh login-shell check.
- **F4 (`restart_required` contract)** — addressed: `not fresh and missing_required` exactly (`src/vibe/vibe_web.py:2147-2156`), mirrored in the setup probe (`src/vibe/vibe_setup.py:250-277`), with positive and negative API tests (`tests/unit/test_setup_systemcheck.py:915-966`) and a browser counter-test (`tests/browser/test_setup_security_ui.py:667-700`).
- **F5 (frontend sequence/banner)** — addressed: sequential re-check (`bin/web/nova-setup.js:2847-2853, 4517-4523`), banner handling, and the 5 s guide poll no longer triggering a doctor run (`bin/web/nova-setup.js:1387-1391`).
- **F6/F7 (`_doctor_json` contract)** — addressed: non-empty array required and every entry must carry `key`/`group`/`ok` (`src/vibe/vibe_cli.py:2487-2520`), covered by noise, empty-array and four invalid-contract cases (`tests/unit/test_setup_systemcheck.py:531-607`).
- **F8 (bash-only limit)** — addressed: `docs/features/GH-369.md:58-63`.
- **F9 (wording)** — not mappable: I do not have the original wording finding, so I cannot confirm the exact sentence it referred to. The current wording is internally consistent except for the one inaccuracy listed below.
- **F10** — not verifiable ("round-1 item not verifiable from available material"; the coordinator also does not know its number).
- **F11 (`run_command`)** — the code contract is addressed: keyword-only `stdin`/`isolate_group`, `DEVNULL`, process-group kill (`src/vibe/vibe_opencode.py:135-219`). The timeout-kill branch is not covered by a test (finding 1 below).

No demonstrable round-1 item remains open other than the test-coverage points below.

## Findings

1. **The new process-group path in `run_command` has no test for its timeout/cleanup branch.** `_stop_process_group` and `_run_command_group` (`src/vibe/vibe_opencode.py:135-177`) are exercised only on the happy path, indirectly through the real-subprocess doctor tests (`tests/unit/test_setup_systemcheck.py:677-757`); no test passes `isolate_group=True` or asserts `stdin` forwarding (grep over `tests/` finds no `isolate_group`). The repo already has mock-based killpg tests (e.g. `tests/unit/test_agent_process.py:272-279`), so this is testable. Severity: minor/medium; the code itself is correct on inspection.
2. **An empty doctor result is rendered as success.** If `doctor_entries()` itself raises, `doctor_fresh` returns `{"entries": [], "fresh": False}` (`src/vibe/vibe_cli.py:2564-2567`); the setup probe then reports `done` / "Alle benötigten Prüfungen sind erfüllt." (`src/vibe/vibe_setup.py:271-277`) and `GET /api/doctor` reports `restart_required: false` with no rows (`src/vibe/vibe_web.py:2142-2157`). Before this change a probe exception became an error step. An empty list can never be a legitimate doctor result, so treating it as an error/waiting state would be safer. Severity: low (pathological path).
3. **Documentation overstates `restart_required` in the fallback case.** `docs/features/GH-369.md:53-57` says that on an incomplete/unparseable fresh check the dashboard reports `fresh: false` / `restart_required: true` and the step uses `systemcheck_restart`. Per the implemented contract (`src/vibe/vibe_web.py:2156`, `src/vibe/vibe_setup.py:264`), that is only true when a required entry is missing; otherwise `restart_required` is false and the step is `done` (as the same doc correctly states at lines 29-32 and the test at `tests/unit/test_setup_systemcheck.py:934-966`). Severity: minor wording.
4. **The `run_command` timeout path on non-POSIX is unguarded.** `_stop_process_group` uses `os.killpg`/`signal.SIGKILL` (`src/vibe/vibe_opencode.py:135-138`). `doctor_fresh` catches the resulting exception, but the child would be leaked on a platform without `killpg` (Windows). Given `doctor_fresh` is explicitly bash-only this does not affect the ticket, but it is worth noting. Severity: low.
5. **The distrobox path of the child `vibe doctor` is untested.** `_main()` may `exec distrobox enter ...` for the doctor child (`src/vibe/vibe_cli.py:3051-3063`), while all subprocess tests set `VIBE_NO_CONTAINER=1` (`tests/unit/test_setup_systemcheck.py:441`). The 20 s budget (`DOCTOR_FRESH_TIMEOUT`) is therefore unproven on a host with distrobox; a cold container start could exceed it and produce a restart hint that a restart would not cure. Severity: low, residual risk.
6. **Test coverage of two frontend adjustments is indirect.** The poll decoupling (`bin/web/nova-setup.js:1387-1391`) has no test asserting that a poll does not hit `/api/doctor`, and the `nova-evals.js` object-shape fix (`bin/web/nova-evals.js:886-889`) is only covered by the browser module `tests/browser/test_activity_ui.py:2736-2762`, which was not part of the recorded round-2 runs. Severity: low; the code is straightforward and correct on inspection.

## Evidence assessment

- The recorded focused runs are internally consistent: every module count matches the number of test methods I found (28, 38, 55 = 13+40+2, 37, 19, 24), and their sum is the stated 201. The RED record and the browser round-1/round-2 counts (18 → 19) match the current file.
- The final tree has no green `full` run: the last full run was exit 7 with 7 failed modules, diagnosed as one real pylint finding (fixed afterwards), a TMPDIR/tmux-socket environment artifact, and baseline-known signatures (`docs/features/GH-369.md:88-103`). I cannot re-verify that diagnosis or re-run the suite here. Given that the post-run delta is a comment-only pylint disable and the affected modules were re-run focused (`test_code_quality`, `test_opencode_adapter`), I consider the focused evidence to carry this package, with the residual risk that no full run exists on the exact final tree.
- The manifest entry (`docs/import-manifest.json:2-21`) lists the seven changed program files, and each appears exactly once in `files`; the format is canonical. I could not re-compute the SHA-256/byte values in this session, so the manifest check result is taken from the recorded evidence.
- Housekeeping: two empty directories, `tmpv1dtc0xj/` and `tmpxnz6mlmk/`, sit in the worktree root (each containing an empty `home/`). They are untracked and invisible to git, but can be removed before handoff.

## Verdict

The ticket's acceptance criteria are implemented and demonstrated, the round-1 items I can map are addressed, and I found no functional defect in the changed code. The findings above are improvements (notably a test for the `isolate_group` timeout path), not blockers.

Verdict: PASS
