# Independent review — GH-160

Reviewed the complete working-tree change set against `b9f2e60`: 10 modified files plus the new `docs/features/GH-160.md`. No unrelated or secret-bearing changes were found. I did not run tests; all execution results below are **supplied evidence**.

## Blocking finding

### Medium — Mobile Ready reordering silently discards the saved Draft order

**Locations:** `bin/web/nova-project.js:1502-1506`, `1584-1593`, `1611-1615`, and `1700-1706`; persisted destructively through `bin/vibe-web.py:2412-2416`.

The mobile strip correctly filters drafts out of its visible `ids`, but both its drag and button reorder paths subsequently call `saveOrder(ids.slice())`. That posts only the visible implementation tickets to `/api/priority`. The API then replaces `PACKAGE_ORDER` with exactly that submitted list.

Consequently, after a user has chosen a Draft order on the desktop, any mobile strip reorder of Ready cards removes all draft IDs from `PACKAGE_ORDER`. A later render reconstructs drafts from `standard`/store order rather than the user's chosen order. This undermines GH-160’s order persistence while leaving the strip visually draft-free.

**Required correction:** When saving a strip reorder, merge the reordered visible Ready IDs into the full shared order while retaining hidden draft IDs and their relative order; running entries must remain anchored. Do not add drafts to the strip itself. Add a browser regression that configures an explicit two-draft order, reorders Ready cards through the mobile strip, and verifies that the draft IDs and their chosen order survive the API write and a subsequent render.

## Criteria and supporting evidence

1. **Draft dragging, state transitions, and persistence:** The desktop implementation is present: movable states include drafts (`bin/web/nova-project.js:205-215`), cards receive `draggable` (`506-512`), Draft and Ready are permitted sources/targets (`911-965`), and same-column persistence collects both boxes and posts through `/api/priority` (`635-670`, `1009-1019`). Supplied browser evidence covers Draft↔Ready transitions and Draft reordering followed by `NV.render()`. The mobile data-loss finding above nevertheless blocks the overall persistence requirement.
2. **No draft prioritization labels:** Drafts are excluded from rank assignment without incrementing the Ready rank (`bin/web/nova-project.js:1276-1287`), and draft cards receive neither a rank badge nor ↑/↓ controls (`447-456`, `1291-1314`). The supplied `test_draft_card_is_draggable_without_priority_ui` exercises the no-badge/no-controls behavior with a draft at the head of the configured order.
3. **Backend order without draft execution:** `priority_view()` retains drafts as `Entwurf` (`bin/vibe_packages.py:1391-1400`), while queue construction still uses `select_package()`, whose readiness check excludes drafts (`623-655`). `normalize_order()` preserves known draft IDs, deduplicates them, and rejects unknown IDs (`1439-1470`). Supplied unit results: `test_priority` — 35 tests OK.
4. **Running lock and GH-133 synchronization:** Running cards remain non-draggable, Running is not a drop target, and running controls remain absent. In-place state/badge/control synchronization remains in `nvpSyncCardState()` (`bin/web/nova-project.js:799-841`). The supplied nine `PrioritizationRulesTest` cases include all three running-lock cases and the external-run in-place update.
5. **Drop tolerance and Ready reorder:** The 0.5px adjustment at `bin/web/nova-project.js:891-900` is narrowly limited to the rounded-midpoint boundary and is directly exercised by the supplied Draft reorder case. Supplied Ready board-reorder coverage also remains green, so no Ready regression is evident.
6. **Documentation and manifest:** The living docs and GH-160 record accurately describe the intended Draft/Ready/Running contract. The manifest contains the GH-160 entry and refreshed entries for exactly the three changed manifest-scope production files. Supplied `check-import-manifest.py` result: OK, 72 files.
7. **Scope and tests:** The changed GH-133-era expectations match the deliberate GH-160 reversal for drafts; the running-lock assertions were retained. No checks, thresholds, or gates were weakened.

Other supplied verification: `test_work_packages` — 141 tests OK; focused Draft↔Ready DnD cases — 3 tests OK; `node --check` OK; `verify.sh quick` exit 0; authorized `verify.sh full` exit 0 with 2905 tests and the three documented baseline-known modules (`BASELINE-OK`). The 10 legacy browser failures are supported as pre-existing by the supplied identical control run at `b9f2e60`.

## Optional suggestion

- **Minor:** `tests/unit/test_work_packages.py:3338-3349` describes `blocked` and `waiting-merge` as forbidden DnD sources, although the coordinator explicitly includes those Ready-column states among movable cards and `NVP_MOVABLE_STATES` implements that. The string checks at `3360-3377` operate on column names and do not behaviorally test those raw states. Correct the docstring and consider a behavioral assertion that blocked/waiting-merge Ready cards are draggable.

Verdict: CHANGES REQUIRED
