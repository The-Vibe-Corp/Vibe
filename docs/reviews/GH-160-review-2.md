# GH-160 focused re-review — round 2

## Round-1 blocker: resolved

The updated `nvpPriorityStrip.saveOrder()` (`bin/web/nova-project.js:1502-1528`) now merges the strip’s reordered visible Ready IDs into `workState.ids` before posting. The `visible[id] && isMovable(id)` predicate ensures that:

- Hidden drafts are not treated as movable slots and therefore retain their canonical positions and relative order.
- Visible running rows remain immovable anchors.
- Only visible Draft-excluded Ready states are permuted.
- Both drag and ↑/↓ paths use this logic (`1591-1607`, `1616-1629`).

For example, reordering the Ready entries in `D1, AP1, R1, D2, AP2` produces `D1, AP2, R1, D2, AP1`: D1, D2, and running R1 retain their slots, with no IDs dropped or duplicated. The strip itself remains draft-free.

## Regression evidence

`test_strip_ready_reorder_preserves_saved_draft_order` (`tests/browser/test_work_ui.py:1563-1634`) genuinely exercises the original failure:

- It starts with interleaved `D1, AP1, D2, AP2`.
- It confirms the strip contains only AP1/AP2.
- It reorders AP1 below AP2 and verifies both drafts remain, their relative order survives, and Ready becomes AP2/AP1.
- It verifies the Draft and Ready orders after switching to desktop and calling `NV.render()`.

The supplied red result before the fix (`'D1' not found in ['AP2', 'AP1']`) demonstrates that the test detects the original defect; the supplied green result afterward demonstrates the correction.

Additional **supplied** results: `PrioritizationRulesTest` — 10 tests OK; GH56/GH67 browser classes — 66 tests OK; JavaScript syntax check, manifest check, and `verify.sh quick` all passed. I did not rerun checks. A further unit-only full run was not necessary for this browser-only focused fix.

No new blocking issue or unintended reorder/data-loss path was found in the changed merge logic. The affected order-persistence criterion is now supported.

Verdict: PASS
