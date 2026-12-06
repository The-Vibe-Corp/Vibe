# Review — GH-237 / RUN-103 (Agent process & server lifecycle encapsulation)

## Summary

The refactor cleanly replaces the three remaining module globals (`AGENT_PID`, `_AGENT_PROC`, `EXTERN_ENDED`) with a single `AgentProcess` class and the `_active_agent` singleton, splits the 138-line `run_agent_in` into four named helpers (27 lines total), and moves the log handle into a `with`-block. I compared every affected region of `src/vibe/vibe_runner.py` line-by-line against the `-baseline` copy of STARTCOMMIT b9a9771 and read the complete new and migrated tests. Behavior is preserved: sandbox argv, private-server handling, key sync, exit codes (2/127), the TERM→wait→KILL order with the race-window fallback, and the `128 + signal` mapping are all unchanged. Findings: **0 Blocker, 0 Major, 0 Minor (required), 3 Nits (suggestions).**

## Acceptance criteria

| Criterion | Status | Evidence |
|---|---|---|
| `run_agent_in` ≤ 50 lines | PASS | 27 lines (`vibe_runner.py:1586–1612`, verified by reading); AST test `RunAgentInStructureTest.test_run_agent_in_has_at_most_50_lines` (`tests/unit/test_agent_process.py:563`) + `test_run_agent_in_delegates_to_named_helpers` pins the four helpers as module-level functions |
| No open log handle on exception between open and start (test with failing Popen) | PASS | `with _open_log(config)` spans open+spawn+stream (`vibe_runner.py:1594–1597`); `RunAgentInStartFailureTest.test_popen_failure_returns_127_and_closes_the_log_handle` (`test_agent_process.py:505`) asserts 127, all handles closed after the failure, **and** that the handle was already open at Popen time (so the with really wraps open+start), plus the error text in log and stdout. Non-trivially falsifiable. |
| SIGTERM during a run ends the whole process group as before | PASS | Real-group tests: `AgentProcessGroupTerminationTest` (`test_agent_process.py:623`, real leader+child ignoring TERM, `stop()` KILL escalation ends both) and `StopAgentGroupFallbackTest` (`test_run_control.py:2752`, real `AgentProcess` harness, assigned/fallback/empty modes). E2E signal anchors preserved: HUP tests with exit 129 and note „extern beendet (Signal HUP)" (`test_run_control.py:2197, 2557–2588`), `StopAroundStartTest` with 4 timed HUP repetitions asserting no orphans (2638), `vibe stop` E2E with live-PID check (2360). Unit: TERM→constant→KILL order proven with a unique wait value (`test_agent_process.py:299–331`); own pgid never signalled (`_terminate_group` guard unchanged, `vibe_runner.py:897–899`). |

All three criteria are supported by implementation location and test evidence; supplied check outputs (252 focused tests OK, manifest OK, ruff pass, quick/package exit 0, full BASELINE-OK with 3299 tests and the 6 known-red modules) are plausible and consistent with the inspected change set.

## Findings

**Nits (suggestions, non-blocking):**
1. `AgentProcess.start(self, argv, env, log_path, *, cwd=None)` accepts `log_path` but never uses it (`src/vibe/vibe_runner.py:931–944`). The handle is owned by the `with`-block in `run_agent_in`; the parameter is ticket-sketch-faithful but dead. Suggestion: drop it or document why it is kept.
2. Behavioral nuance in a rare path: if `open(config.log, "ab")` itself raises (`_open_log`, `vibe_runner.py:1494–1497`), the exception now propagates before the agent starts — an already-started private opencode server is only stopped by `_main`'s unconditional finally (`vibe_runner.py:4462–4463`) instead of immediately. Since nothing catches exceptions from `run_agent_in` before `_main`, the server is never leaked beyond run end. No action required; noted for awareness.
3. On a failed spawn (127), the log file is now created before `Popen` instead of only on successful start (baseline opened it inside `_stream_agent_output`). Cosmetic; a direct consequence of the required with-block and harmless.

**Weakening check:** none found. Migrated assertions match baseline strength exactly (`agent.stop()` once + instance fields reset vs `stop_agent_group()` once + globals reset; AST try-handler tests moved to `_wait_and_collect` unchanged; architecture guard tightened from `GLOBALS = {"AGENT_PID", "_AGENT_PROC", "EXTERN_ENDED"}` to `GLOBALS = set()` — stricter, `test_runner_package_phases.py:2177`). New coverage is genuinely additional (real process-group kill, log-handle lifecycle, AST line limit). The stop harness was simplified from reflective global mutation to direct instance fields — more deterministic, same three scenarios.

## Deviations from the ticket sketch — assessed

- **Server keeps `stop_private_server`:** justified. The private server has its own pid-file lifecycle (started via `setsid --fork`); folding it into `AgentProcess` would conflate two lifecycles without meeting any criterion. Documented in `docs/features/GH-237.md` (Scope note) and `docs/features/current/runner.md` ("The private opencode server is stopped separately").
- **`start` gains `cwd`:** necessary — the agent must run in the worktree directory; documented in the feature doc. Reasonable.
- **SERVER_ARGS/RUN_ID/STOP out of scope:** confirmed — the GH-232 manifest entry states these moved to `RunConfig`/`RunSummary` in RUN-101; `config.run_id` and `summary.stop` are dataclass fields here. The scope note documents this correctly.

Documentation is complete: new delivery record `docs/features/GH-237.md` (English, correct links), new "Agent process lifecycle" section + record link in `docs/features/current/runner.md`, index entry in `docs/features/README.md:65`, and a GH-237 exception record with refreshed runner.py size/SHA in `docs/import-manifest.json`. No secrets or sensitive paths in any doc or manifest entry.

## Verification limits

- Shell and Git access were denied for this session (permission-rejected on every attempt). I could not run any checks or generate a Git diff. The change set was reconstructed by reading the worktree files and diffing mentally against the `-baseline` copy of b9a9771, which is the committed STARTCOMMIT state; `git status`-level confirmation of the untracked/modified file list was not possible. All files named in the review assignment were inspected in full for the relevant regions.
- Supplied check outputs were assessed for plausibility only (module set matches the changed files, test counts consistent with observed test volume, manifest/ruff/format claims consistent with the code style as written); they were not re-executed.

Open points: none beyond the three non-blocking suggestions.

Verdict: PASS
