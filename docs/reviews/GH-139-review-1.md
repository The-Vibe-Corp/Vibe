# Independent Review — GH-139: Continue and stop button in Output view

Scope: read-only review of the uncommitted change set in the isolated package
worktree (branch `feature/m0p/gh-139`, start commit `bd5a919`). No files were
edited.

## Findings by severity

### Blocking / major
None found.

### Minor / non-blocking
1. **Brief pre-poll state flicker.** `bin/web/nova-output.js:690-695` calls
   `syncControls()` before the first `/api/run-state` response, so an actually
   active run renders Continue visible and Stop hidden until `pollState()`
   resolves (`:440-451`). The steady state is correct and the browser tests
   use explicit waits, so this does not violate the acceptance criterion; it
   is a cosmetic transition only.
2. **Equal width relies on label length staying below the shared minimum.**
   `bin/web/nova.css:1464` gives both buttons `min-width: 7rem`; the current
   German/English labels ("Fortsetzen"/"Continue", "Stoppen"/"Stop") fit, and
   the geometry test confirms equality. A substantially longer future
   translation could make the widths diverge; the test would catch it.
3. **Full verification result is baseline-accepted, not green.** Supplied
   evidence reports `bash scripts/verify.sh full` with exit 7 (2830 tests,
   65/79 modules OK) and five "new" signatures that are identical to a clean
   clone of `bd5a919`; baseline unchanged per GH-132 precedent. I did not
   independently re-run the full suite (see Verification limits).

## Acceptance criteria status

| Criterion | Status | Evidence |
|---|---|---|
| 1. Running/starting → Stop visible, Continue not visible | **Met** | `bin/web/nova-output.js:428-438` (`stopButton.hidden = !running`, `continueWrap.hidden = running`), `:440-451` (poll). Matrix test `tests/browser/test_output_ui.py:4766-4814` covers `starting` and `running`; also `ContinueAvailabilityTest:2541-2555`, `ControlsTest:4652-4698`, `ControlsPlacementTest:3619-3676`, `StopTest:2558-2593`. |
| 2. Stopped/aborted/ended/paused/failed/finished/blocked/no run → Continue visible, Stop not visible | **Met** | Same `syncControls()` logic; inactive states collapse to `running === false` from `/api/run-state`. Matrix test `:4806-4813` covers all six inactive states plus no registry entry; `ContinueAvailabilityTest:2511-2539`, `ControlsTest:4700-4729`, `StopTest:2582-2592`. |
| 3. Both buttons equal rendered size, not full width | **Met** | `bin/web/nova.css:1456-1471` (`.nv-out-actions` flex row, `min-width: 7rem`, `.nv-out-continue` column with `align-items: flex-start`); global `[hidden] { display:none !important }` at `:396` keeps hidden wrappers effective. DOM restructure at `bin/web/nova-output.js:284-301`. Geometry test `:4816-4881` measures width/height and non-stretching; supplied red run measured 82.625 px vs. 1318 px, green run equal widths. |
| Retained: session title/hint | **Met** | `syncContinue()` at `:417-426` unchanged in behavior; called from `syncControls()` (`:437`) and `pollAgents()` (`:559`). Contract test `:4700-4729`. |
| Retained: disabled without session | **Met** | `continueButton.disabled = !hasSession` at `:419`; hint/title text retained at `:420-425`. Test `:4731-4760`. |
| Retained: classic view unaffected | **Met** | Classic `outputView` untouched (`bin/web/app.js:787, 859-913`, notably `cont.hidden = !(session && !running)` at `:910`); classic browser tests pass unchanged (`ContinueTest:3118-3164`, `ContinueAvailabilityTest`, `StopTest`, `MainAgentHighlightTest`, `ContractTest`). |

## Blocker assessment

No blockers. The implementation is minimal, uses the existing `running`
signal, introduces no backend change, and does not touch production or personal
configuration. Documentation is complete: `docs/features/GH-139.md`,
`docs/features/current/runs-output.md:108-114`, `docs/features/README.md:125`,
`docs/trilium-index.md:98` (note `tHWxwOBKIbg6`, German scope/how-to per
supplied evidence). The import manifest entry and both runtime hashes/byte
counts were updated and verified by the reviewer: `902c2db6…` / 37864 bytes
for `nova-output.js`, `46eecbea…` / 83842 bytes for `nova.css`;
`python3 scripts/check-import-manifest.py` → `OK: 71 Dateien …`;
`git diff --check` → clean.

## Verification limits

- The reviewer directly verified the source, tests, docs, manifest
  hashes/bytes, `python3 scripts/check-import-manifest.py`, and
  `git diff --check` in this worktree.
- The reviewer did **not** re-run the red/green focused unittest command,
  `node --check`, `verify.sh quick/package/full`, or query Trillium; those
  results are taken from the orchestrator-supplied evidence. The full-suite
  exit 7 with a byte-identical baseline clone comparison is accepted as
  supplied (precedent GH-132), not independently reproduced.
- Review was read-only; no file was modified.

Verdict: PASS
