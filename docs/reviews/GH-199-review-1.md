# Review Report — GH-199 (round 1)

## Scope

Full change set inspected against starting commit `515b5d1` (branch `feature/korbat/gh-199`, working tree, uncommitted): `bin/vibe_runner.py`, `bin/vibe_harness.py`, `docs/features/current/runner.md`, `docs/import-manifest.json`, `tests/unit/test_documentation_contract.py`, `tests/unit/test_local_git_runner.py`, plus untracked `docs/features/GH-199.md`. Unchanged collaborators were inspected for interaction effects (`bin/vibe_sandbox.py`, `bin/vibe-web.py`, `bin/vibe_core.py`, `docs/features/current/security-sandbox.md`). No files modified; no tests run by me — all check results cited are supplied by the orchestrator/coder, everything else is my inspection.

## Findings by ticket

**AP8-T1 — baseline in the private server sandbox: SATISFIED.**
- `start_private_server()` (vibe_runner.py:563-576) appends `--write-dir BASELINE` after the worktree write-dir when the sandbox is on and the baseline exists; the worktree bind is preserved (asserted by the new bind-list test).
- `SERVER_JSON` records a baseline identity (path realpath, device, inode) in `private_server_file_write()` (:504-520) via `_baseline_identity()` (:435-447).
- `private_server_healthy()` (:462-492) rejects all four transitions: different baseline directory, replaced inode at the same path, baseline appearing after a server started without one, and baseline disappearing. A legacy `SERVER_JSON` without the key is treated unhealthy (safe direction). `vibe-web.py` reads only url/port from server.json, so the new key is harmless.
- Baseline recreation invalidates the running server: `ensure_baseline()` (:981-1014) calls `stop_private_server()` after successful recreation; both call sites (`create_worktree()` reconnect :1072 and fresh :1101) precede `run_agent_in()` → `ensure_private_server()` (:1179-1181), which restarts and binds the new inode. `SERVER_JSON` is per-package (`LOG + ".server.json"`, :2200), so the stop cannot hit another package's server.
- `run_agent_in()` (:1158-1178) and `verify_run()` (:876-917) are untouched per diff — existing worktree/P write paths unchanged.
- Evidence note: no live end-to-end write probe from an agent session was supplied. The binding uses the identical `--write-dir` → rw-bind mechanism the AP8 audit already validated empirically for the worktree, and `vibe_sandbox.py` is unchanged, so "outside remains denied" holds by construction. I judge the criterion supported; flagging the missing live probe only as context, not a blocker.

**AP8-T2 — prompt and runner.md: SATISFIED.**
- Prompt (vibe_runner.py:2655) now says "Committe im Paketbranch mit dem Präfix"; "Committe dort" is gone. "beschreibbare Baseline" (:2651-2652) is now truthful: the private-server sandbox binds it writable; the non-private-server client-wrapper and Pi paths keep the pre-existing baseline bind (limitation honestly recorded in GH-199.md). The prompt is only reached after `ensure_baseline()` succeeded, so the baseline always exists at prompt time.
- `docs/features/current/runner.md:22-31` matches the implemented behavior (private server sandbox mounts it writable, no commits there, scratch only, deleted at package end).

**AP8-T3 — PLATFORM_INSTRUCTIONS and contract test: SATISFIED.**
- `bin/vibe_harness.py:552-556` adds the "### Scratch baseline" section (location, contents, no-commit rule, end-of-package deletion, not-writable fallback). Single source of truth propagates via `vibe_core.py:173` and the `platform-instructions` subcommand.
- The contract test adjustment is meaningful: `PlatformInstructionsCommandTest` runs the real CLI subcommand in an isolated environment and checks the *written* file against the new heading plus seven content fragments — not a tautological or source-regex check. `pi-infra/` is confirmed absent from this repo (glob), correctly documented as out of scope.

**AP8-T4 — behavioral regression test: SATISFIED (red-before by inspection).**
- The regex `BaselineWiringTest` is fully removed; no `re` usage remains in `test_local_git_runner.py`.
- New `PrivateServerBaselineSandboxTest` is behavioral: it loads the runner module, fakes port/curl/process start, and asserts (a) the actual sandbox-wrapper argv contains both `--write-dir` targets, and (b) the health decision for reuse/rejection across all baseline transitions plus `ensure_baseline()` invalidation.
- Red-before: no observed red run was supplied. I verified by inspection of the pre-change source (visible in the diff): the old `start_private_server()` never emits the baseline bind and old `private_server_healthy()` ignores the baseline, so the bind-list test and all four "not reused" tests provably fail against `515b5d1`. Green-after is supplied (focused run exit 0, 117 tests, 1 skip; full run `BASELINE-OK`).

**AP8-T5 — decision documented: SATISFIED; reasoning is sound.**
- `docs/features/GH-199.md` documents "keep the documented behavior" with correct provenance, which I verified: `security-sandbox.md:29-31` documents `/tmp/opencode` and the project directory as default write targets, and `vibe_sandbox.py:956-958` appends `git_common_dir(project)` to the write dirs (commits from a worktree write `P/.git`). No behavior change (no diff in `vibe_sandbox.py`). Restricting `P` to `.git` would indeed be a product-wide default change beyond this package; the operator escape hatch via `.vibe/permissions.json` is named correctly. T5 is optional and its acceptance ("decision documented") is met.

**General — no blockers.**
- No test weakening (regex test replaced by stronger behavioral tests; contract test extended); `docs/verification-baselines.md` and `scripts/` untouched; full run `BASELINE-OK` with only the four committed baseline modules, none of which this change touches.
- Manifest: new GH-199 entry plus updated bytes/SHA-256 for both bin files; `check-import-manifest.py` exit 0 (supplied, 103 files); the "Paketausnahme analog GH-173" precedent matches prior entries.
- The only extra hunk is a black reflow of an adjacent string in `_run_package_loop` (:2698-2701) — no behavior change; ruff/black green (supplied) is consistent.
- Docs in English (GH-199.md, runner.md, platform section); German manifest/test docstrings follow existing file conventions. No secrets (the test password "geheim" is a fixture string in a temp dir).

## Blockers

None.

## Optional suggestions (non-blocking)

1. `tests/unit/test_documentation_contract.py:327` — the docstring still says "the five headings", but `SECTION_HEADINGS` now has six entries.
2. `docs/features/GH-199.md:52` — the focused run is recorded as "(51 tests, 1 skip)" for three modules, while the supplied evidence covers five modules (117 tests, 1 skip); aligning would avoid confusion for future readers.
3. `tests/unit/test_local_git_runner.py` (`test_recreating_the_baseline_invalidates_the_running_server`) — the final assertion would also pass without the new `stop_private_server()` call, because the recorded inode mismatch alone invalidates the server; the explicit stop's immediate-kill effect is not directly distinguished. Acceptance-level behavior (server not reused after recreation) is covered either way.

Verdict: PASS
