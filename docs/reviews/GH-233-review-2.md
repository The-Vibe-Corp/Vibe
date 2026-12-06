# Focused Re-Review — GH-233 (Round 2, post-janitor delta)

**Scope reviewed:** Only the delta since round 1 in the working tree of the GH-233 package worktree (branch `feature/m0p/gh-233`, start `2249caa`): the two janitor simplifications in `src/vibe/vibe_runner.py`, plus the non-code deltas (`docs/reviews/GH-233-review-1.md`, `docs/features/README.md` link, `docs/import-manifest.json` hash refresh). Round-1 conclusions (docs/reviews/GH-233-review-1.md, verdict PASS) are taken as given and were spot-confirmed where the delta touches them.

**Counts:** Critical 0 · High 0 · Medium 0 · Minor 1 (coordinator handoff note, non-blocking).

## Review focus 1 — `_package_prepare_phase` ok-chain (src/vibe/vibe_runner.py:3587–3605)

Equivalent to the old sequential break-on-first-failure flow:

- **Call order identical:** `_prepare_remote` → `_prepare_worktree` → `_prepare_notes` → `_prepare_prompt`. The section bodies in the diff against `2249caa` are the old inline code verbatim (only renames `remote_prepare_*` → `remote_*` and ruff formatting); `_prepare_worktree` begins exactly at the old `summary.packages += 1` continuation point after the non-fatal `github-pull` warning.
- **Short-circuiting identical:** each `if ok:` guard skips all later sections; `_block_package` still executes inside the failing section, so `summary.stop`/`summary.block_reason` are set at the same decision points, and nothing runs between the failing section's return and the result construction. Tests prove this at three positions: only-remote runs on remote failure (tests/unit/test_runner_package_phases.py:1903–1922), stop after worktree failure (:1924–1944), and the table-driven rows run the **real** orchestrator through command-level fakes for all three old break paths incl. copy-notes (:943–950).
- **Result fields identical:** old code used the remote-phase locals at all four return sites; the new single result uses `remote.remote_mode/remote_rc/remote_output` in every outcome, `stop=summary.stop`, `block_reason=summary.block_reason` read at return time, and `action="proceed"` only when all four sections ok. Length 19 lines (3587–3605) matches the supplied AST number.

## Review focus 2 — `_finish_compose` explicit construction (src/vibe/vibe_runner.py:4067–4091)

Equivalent for every call path:

- **No hidden field loss:** all 12 `FinishResult` fields (:346–358) are set explicitly; the `waiting` routing flag correctly stays on `FinishStepResult` only.
- **Defaults on absent steps equal dataclass defaults:** `merge=None` → `merge_rc=0`, `merge_output=""`, `waiting_reason=""`; `local=None` → `remote_pull_output=""` — exactly the `FinishResult` defaults (:352–358), which is what the old `FinishResult(**fields)` dict-spread produced for omitted keys.
- **Mutual exclusivity:** all 8 call sites (:4105, :4113, :4121, :4131, :4138, :4146, :4155, :4162) pass at most one of `merge`/`local`; `delivery` is always a real `FinishStepResult`. No path can set both.
- **Per-path values match the old start-state constructors** (checked against the removed lines in the `git diff 2249caa` hunks): local failure/success carry `remote_pull_output` via `local.remote_pull_output` (both `_finish_local_integration` returns set it); waiting carries `merge_rc/merge_output/waiting_reason`; the no-auto-merge fallback keeps an empty `waiting_reason` (old also unset); blocked paths pass `verified_squash=state.verified_squash`, which round 1 already proved equals the old constructors' values — its only write sites are :3951/:4005/:4059, and any reachable path to the ff-failure/direct-merge-failure decision points enters finish with the state default 0. Delivery failure maps `remote_out/complete_rc/complete_output` and leaves `worktree_session` empty, matching the old constructor. Field mapping is asserted per branch by the orchestrator tests (:1964–1987 local, :1989–2010 waiting incl. merge fields and reason, :2012–2029 direct, :2031–2047 integration failure, :2049–2071 delivery failure).

## Review focus 3 — new bugs / drift / full-run necessity

None found. The simplifications are call-site- and default-preserving; the untouched section bodies, error texts, and state transitions are already covered by round 1's line-by-line comparison, and the supplied 93-test module run (orchestration, sections, 13-row early-return table, AST guard) passes on the current state. **No reason to require another full run:** per the project rules, narrowly scoped post-review fixes are validated by the checks covering their impact; the dedicated module suite exercises exactly these two functions, and `verify.sh quick` includes the manifest recomputation that pins the file bytes. A full run would add no coverage of these functions.

## Review focus 4 — docs/manifest

- `docs/import-manifest.json` GH-233 entry (:11–18) still declares scope `src/vibe/vibe_runner.py` only with an accurate description; hash-table entry (:2792–2794) is `151917` bytes / `f62809f0…aace`, matching the supplied post-janitor values and the supplied `check-import-manifest.py` result (`OK: 106 files match`).
- `docs/features/README.md:64` now links `GH-233.md` (round-1 minor suggestion addressed).
- `docs/features/GH-233.md` remains accurate: it describes behavior (section tables, early-return table, compose field list), not the removed break-block/dict mechanics, so nothing went stale.

## Findings

**Required fixes:** none.

**Minor suggestion (optional):**
1. Handoff reminder for the coordinator: record the post-review janitor simplification in `docs/features/GH-233.md` under the reserved placeholder (`<!-- ORCHESTRATOR: add post-review edits here after PASS. -->`, line 137), as the project rules require post-review edits to be recorded in the delivery record. Bookkeeping only; no code or content defect.

## Verification limits

- Most shell commands were permission-blocked in this session (`git status`, `git show`, `sha256sum`, piped greps), so I could not recompute the runner SHA-256 or diff directly against the uncommitted round-1 snapshot. Equivalence was established from the full `git diff 2249caa` hunks (old inline code vs. current code), the `FinishResult`/`FinishStepResult`/`PrepareResult` dataclass definitions, the current test file, and the round-1 report's per-path compose analysis, whose described call-site values match the current code exactly.
- All check outputs (93-test module run, manifest checker, ruff, `verify.sh quick`, AST numbers) are the coordinator's supplied results on this state, not my own runs; they are internally consistent with my static findings (e.g., manifest hash string matches the supplied post-janitor SHA; 19/25-line function spans match the AST claims).
- The Trillium documentation page remains the coordinator's handoff step, as in round 1.

Verdict: PASS
