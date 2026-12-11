# GH-305 Independent Review

## Summary

The change set implements a positive-proof subagent liveness projection, run-end retirement of stale `running` entries, and a grace-based UI that no longer deletes cards on a single poll. I inspected every listed file (9 tracked modifications plus the new `docs/features/GH-305.md`) against the supplied starting commit `e92464a`, using direct reads and the adjacent `<worktree>-baseline` scratch copy for before/after comparison.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 2 (optional suggestions).

## Acceptance criteria

| # | Criterion | Status | Implementation / verification evidence |
|---|---|---|---|
| 1 | Empty active map + state `running` ⇒ entry still returned, not `[]` | **PASS** | `src/vibe/vibe_web.py:425-443` (`_live_subagent_status` returns `waiting`/`unknown`, never `completed`, on absence from active map); `:610-619` (unreachable server ⇒ `unknown`, entry kept); `:625-631` (state entry absent from live list ⇒ `unknown`, entry kept). Tests: `tests/unit/test_output_view_api.py:4306-4334` (empty active map), `:4335-4359` (unreachable server); `tests/unit/test_output_view_runner.py:2269-2308`. |
| 2 | `idle >= busy` with idle timestamp ⇒ ended + completed | **PASS** | `src/vibe/vibe_web.py:432-443` (`_seconds(idle) >= _seconds(busy)` with both present ⇒ `("completed", idle)`), `:483-495` (projection sets `ended`). Tests: `test_output_view_api.py:4361-4392` (asserts `completed` and `ended=1700000005`), `:4394-4422` (busy>idle ⇒ running), `:4446-4474` (active running wins over stale idle), `:4476-4520` (active map unavailable). |
| 3 | After run end the subagent list is empty | **PASS** | `src/vibe/vibe_web.py:610-611` (`subagents_of` early return when run inactive) and `:1984-2000` (`_get_subagents` returns `entries=[]` and `running=false` when no live register entry); `src/vibe/vibe_runs.py:374-407, 1268-1280` (retire all active entries in `finish`, OSError-safe, outside lock). Tests: `test_output_view_api.py:4572-4592`; `test_output_view_runner.py:2452-2499` (finished⇒completed, stopped⇒cancelled, state file emptied); browser `test_output_ui.py:3164-3169`. |
| 4 | UI: no card deletion after one poll; focus/expanded survive; run end clears | **PASS** | `bin/web/nova-output.js:479-503` (four states + normalization), `:595-661` (3-absent-poll grace, completed history kept, `runEnded` clears all, focus/expanded untouched on status change, no refetch of completed at `:644-645`). Tests: `test_output_ui.py:3120-3169` (status changes, focus/expanded preserved, removal only at `running:false`), `:3171-3201`, `:3203-3235`, `:3237-3263`. |
| 5 | Tests: fake server empty active map, busy/idle, >100 sessions pagination, browser flicker | **PASS** | Empty active map `test_output_view_api.py:4306`; busy/idle `:4361`, `:4394`; pagination `:4522-4570` (state file empty, 150 children, asserts 2 session requests and a `cursor=` request) plus browser `test_output_ui.py:3266-3290`; browser flicker `test_output_ui.py:2992-3263`. |

## Findings

### Required fixes
None. No Critical, High, or Medium finding was identified.

### Optional suggestions (Minor)

1. **New pill states have no dedicated CSS** — `bin/web/nova.css:780-797` defines styling only for `data-state="running"` and `"stopped"`. The three new states emitted by `setPill` (`bin/web/nova-output.js:498-503`: `waiting`, `unknown`, `completed`) fall back to the neutral base pill, so terminal vs. uncertain states differ only by label text. Consequence: reduced at-a-glance clarity in the summary strip and cards. Suggested correction: add rules for the three `data-state` values using existing tokens (`--nv-warn-bg`, `--nv-ok-bg`, etc.). Non-blocking.

2. **Browser pagination test does not isolate pagination** — `tests/browser/test_output_ui.py:3266-3290` uses `seed_subs` (`:1508-1525`), which writes all 101 children into the state file as `running`. Because state-file entries remain visible even without live data (by design, AC1), the page-2 card would still render (as `unknown`) if pagination were removed. Consequence: the browser test overstates pagination coverage. The real proof is the unit test at `test_output_view_api.py:4522-4570`, which seeds an empty state file. Suggested correction: assert the page-2 card's status is `running`, or seed the state without that child. Non-blocking.

## Test-coverage assessment

Coverage is feature-organized, assertion-rich, and maps cleanly to all five acceptance criteria. Negative cases are present (busy>idle, active wins over stale idle, active map unavailable, unreachable server, three-absent-poll boundary, completed-entry immediate removal). Existing GH-104 expectations were intentionally superseded (`test_output_view_runner.py:2259-2387`, `test_gh104_subagent_cleanup.py:418-453`) to match the corrected contract — these are contract changes, not weakened checks. I found no assertion that was weakened merely to obtain a pass.

Supplied check output (not re-run by me, per reviewer role): focused unit suites 119 tests OK; browser suite 41 tests OK; `verify.sh quick` exit 0; `verify.sh full` exit 0 with 3932 tests and `BASELINE-OK` (8 known-failing modules). I did not execute tests myself, so these results are reported as supplied evidence.

## Verification limits and residual risk

- **No shell/git access** in this session (`permission.rejected`). I could not independently enumerate untracked files or recompute SHA-256/byte counts in `docs/import-manifest.json`; I relied on the supplied change set and read each listed file. The GH-305 manifest entry does exist at `docs/import-manifest.json:2900-2908` and lists all three production files with rationale.
- **Trilium documentation:** a search of the knowledge base found no GH-305 scope page. `docs/features/GH-305.md:89` says it was "created at package close" — this claim was unverified at review time. Per `AGENTS.md:38`, report status and continue; ensure the page is actually created and verified before handoff, or correct the claim. (Orchestrator note: the page was created after the review as note `nFiBZh3vP17x`; the delivery record is updated accordingly.)
- **Run-end retirement is outside the registry lock** (`src/vibe/vibe_runs.py:1268-1280`). Concurrent `finish` calls for different runs of the same project could race on the subagent state file read-modify-write, though the atomic write limits corruption and the OSError guard protects the run finish. Low likelihood, no dedicated concurrency test; not a blocker.
- Living feature doc `docs/features/current/runs-output.md:77-97` was updated consistently; the "current as of 2026-11-25" header at line 3 was not refreshed to the 2026-12-11 package date (cosmetic).

Verdict: PASS
