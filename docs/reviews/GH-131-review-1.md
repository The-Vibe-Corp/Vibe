# GH-131 — independent review (round 1)

Ticket: GH-131 "modell quick Filter". Start commit:
`81ca71b23e7cf39c64329876238b76b9667f1433`. Branch: `feature/m0p/gh-131`.
Review mode: independent, read-only; autonomous run.

## Reviewed change set

- Modified: `bin/web/nova-widgets.js`, `bin/web/nova-settings.js`,
  `bin/web/nova-agents.js`, `bin/web/nova-project.js`, `bin/web/nova.css`,
  `bin/web/i18n.js`, `docs/import-manifest.json`,
  `docs/features/current/agents-models.md`, `docs/trilium-index.md`.
- Added: `docs/features/GH-131.md`, `tests/browser/test_quick_filters_ui.py`
  (10 browser tests).
- Trillium note `qWacVWOXaXRW` (German) verified to exist.

## Review history

An initial pass and a focused re-review each raised findings and reached the
agent step limit before issuing a verdict. Every raised finding was resolved
before the final confirmation pass:

1. Axes were derived from every key of `model_details`, which can include
   catalogue-only entries absent from the live model list. Fixed by
   `nvQuickDimensions(details, availableIds)`; the list passes `data.models`
   and `NV.modelCombobox` forwards its offered ids. A dedicated browser case
   injects a ghost catalogue entry and asserts its values never appear.
2. The `Max. Ausgabe` axis read only `fakten.ausgabe`, but models.dev enrichment
   emits `fakten.max_output` and top-level `max_output`. The dimension now falls
   back across all three shapes; a dedicated browser case proves all of them
   produce one axis with working filtering.
3. The agent editor in the sit-down sidebar still uses a native `<select>` for
   its model field. Documented scope decision: a native select has no searchable
   dropdown surface, so the search-before-filter requirement does not apply and
   the widget was deliberately not replaced.

## Acceptance criteria

- Quick filters above the model list, inside all four model comboboxes, and
  with shared per-dimension state: confirmed in code and browser tests.
- Options derived dynamically from currently available models only; unknown and
  meaningless values never offered: confirmed.
- Multiple filters combine with AND and with the existing configured-models
  toggle; reset clears all axes: confirmed by browser tests.
- Combobox search applied before filters, search text preserved on re-render:
  confirmed in `buildItems()` and browser tests.
- Responsive layout at 390 px: confirmed by browser test.
- Existing tests remain functional: settings model/profile and combobox
  regression suites green.

## Verification evidence (observed, supplied to reviewer)

- `python3 -m unittest tests.browser.test_quick_filters_ui -v` → 10 tests OK.
- Settings model/profile regressions → 14 tests OK.
- `tests.browser.test_agents_ui.ComboboxWidgetTest` → 1 test OK.
- `bash scripts/verify.sh quick` → Exit 0.
- `bash scripts/verify.sh package` → Exit 0.
- `bash scripts/verify.sh full` → Exit 7: 2827 tests, 65/79 modules passed;
  12 modules accepted by the committed baseline plus `test_release` and
  `test_repository_hygiene`. Both flagged signatures were reproduced
  **identically** in a control run at the starting commit in the same
  environment (absolute home paths in older, untouched tracked docs; baseline
  last updated at GH-98). No local baseline overlay exists and no GH-131 file
  appears in any failure. This is pre-existing baseline drift, not a regression
  from this package.

## Findings

Critical 0, High 0, Medium 0, Minor 0 outstanding. Verified only against the
final change set; the full-run exception above is documented as evidence.

Verdict: PASS
