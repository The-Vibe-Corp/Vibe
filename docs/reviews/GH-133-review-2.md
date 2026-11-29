# GH-133 — Review round 2 (focused)

Focused follow-up to round 1. Scope: verify that the Medium run-start
propagation finding is resolved; do not re-review the whole package.
The reviewer relied on file reads and the supplied check output (shell/Git
access was unavailable in its session).

## Checks

1. **Transition guard** — satisfied. `nvpStartRunPoll` in
   `bin/web/nova-project.js` keeps a `previousRunning` tracker and renders once
   only when `status.running` flips in either direction and a
   `[data-nv-work-view]` is present. The first poll (tracker `null`) and
   unchanged polls do not render; pill, start/stop buttons and resume-busy
   state still update on every poll.
2. **New regression case** — satisfied. Before the fix,
   `PrioritizationRulesTest.test_external_run_start_refreshes_the_affected_card_in_place`
   failed on the intended assertion (missing running badge) while the run pill
   and store state were already correct. After the fix the case, the full
   `PrioritizationRulesTest` (8 tests) and the GH56/GH67 browser suites
   (65 tests) pass.
3. **New defects** — none indicated. The one-render-on-flip design retains
   per-poll busy updates and shows no render loop or stale tracker.
4. **Exit 7 assessment** — unchanged and acceptable. The fix is JS-only and the
   unit set was re-run (`Ran 176 tests`, only the three known
   `NovaWaitingSurfaceTest` failures); `quick` and `package` are Exit 0.

No new blocking findings. Round-1 blocker resolved.

Verdict: PASS
