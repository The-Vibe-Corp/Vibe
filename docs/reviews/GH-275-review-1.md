# Review GH-275 — Runde 1

# Independent Review — GH-275 „UI Anpassungen"

## Summary

The full uncommitted change set against base `e01f496` was inspected: 5 production files, 8 tester-owned browser test files, and 6 documentation/evidence files. Eight of nine ticket criteria are implemented and backed by focused browser assertions; the gate-column removal, input-style unification, GitHub link, cost grouping, and overlap fixes are covered by meaningful, non-tautological tests, and the gate tests were correctly rewritten to assert absence of the removed hooks rather than weakened.

Two blocking issues remain: a user-visible/a11y defect in the new collapsible cost groups (the month label is destroyed on first activation, and the tests do not pin it), and a complete lack of verification evidence for the access-security spacing change. Three optional suggestions concern live-language switching, cross-project expand-state leakage, and `aria-controls`.

Finding counts: Critical 0 · High 0 · Medium 2 · Minor 3.

## Acceptance criteria

| # | Criterion | Status | Implementation / verification evidence |
|---|---|---|---|
| 1 | Home search hit counter must not overlap the search field | **PASS** | `bin/web/nova.css:952` replaces the negative top margin with `var(--nv-space-2)`; `tests/browser/test_home_ui.py:974-1007` measures `input[data-nv-project-search]` and `p[data-nv-search-count]` boxes and asserts the counter starts below the input bottom. |
| 2 | Agenten subview heading reads only “Agenten” | **PASS** | `bin/web/nova-agents.js:126,141,186` use `tr('Agenten')`; `'Agenten': 'Agents'` exists in `i18n-en-1.js:124`. `tests/browser/test_agents_ui.py:515-560` compares heading to the tab label and separately asserts the main navigation still contains “Teams”. |
| 3 | GitHub issue icon behind ticket number, every type/status | **PASS** | `bin/web/nova-project-list.js:78-124` (repo/issue detection, anchor with `href`, `target="_blank"`, `rel="noopener noreferrer"`, `aria-label`, propagation stop), wired into board/list/done card via `:209-212,260,278,296,327-341`. Backend `vibe_services.project_detail` supplies `github.enabled/repo` and `_ticket_row` supplies `github` for task/feature/bug/feedback. `tests/browser/test_project_ui.py:4315-4415` checks F1/F5/B7/done FB-1, absence on F7, href/target/rel/label, and that the click does not open the detail panel. |
| 4 | Project settings AGENTS.md textarea uses full width | **PASS** | `bin/web/nova.css:1989-1993`; `nvpLabel()` (`nova-project-core.js:45-47`) creates the required `label.nv-field` wrapper. `tests/browser/test_project_ui.py:2966-2996` measures textarea vs. label width at 1500 px. |
| 5 | All inputs follow the shared Nova style | **PASS** (with Minor 2) | `bin/web/nova.css:718-734` extends the shared declaration to `.nv-editview-body` and `.nv-question-card`; combobox padding (`:1035`) and monospace textarea font (`:2037`) remain as documented exceptions and win by later/equal-specificity ordering. Verified by style-comparison helpers in `test_settings_ui.py:163-225`, `test_questions_ui.py:345-385`, `test_teams_ui.py:443-490`, `test_verify_scripts_ui.py:67-104`. |
| 6 | Costs: sessions grouped under collapsible months, month rows unchanged | **CHANGES REQUIRED** | `bin/web/nova-evals.js:325-431` groups packages by month, keeps the five `[data-nv-cost-month-field]` values, adds `button[data-nv-cost-month-expand][aria-expanded]` and hidden `div[data-nv-cost-month-rows]`, with a final “Ohne Monat” group and empty-data fallback. `tests/browser/test_activity_ui.py:1821-2150` pins grouping, default collapse, toggle, and unchanged month text — but misses the label regression (see Medium 1). |
| 7 | Global AGENTS.md hint no longer overlaps state row; “Vorhanden” styled | **PASS** | `bin/web/nova.css:576` makes `[data-nv-global-agents-hint]` a block with bottom margin; `nova-settings-base.js:443-447` emits a `span.nv-pill` (with `nv-warn` when missing). `tests/browser/test_settings_ui.py:3118-3185` measures hint/row/button geometry and requires `.nv-pill`. |
| 8 | Access security: more space before “Netzwerk (erweitert)” | **NOT VERIFIED** | `bin/web/nova.css:667-671` adds `margin-top: var(--nv-space-3)` to `.nv-access-network`. No browser test, geometry assertion, or documented focused check exists anywhere in `tests/` for this selector or text (see Medium 2). |
| 9 | Gates: remove empty “Herkunft” and duplicated “Wirksam” columns | **PASS** | `bin/web/nova-settings-base.js:925-1012` removes both `<th>`, the origin/effective cells, and the now-unused `gateOriginText` export; deviation badge, override input, and save payload stay. `tests/browser/test_settings_ui.py:828-860,1655-1662,2282-2296,3498-3538,4991-5046` assert header text and absence of both hooks in all contexts; no stale production reference remains. |

## Required fixes

**Medium 1 — Collapsed-month toggle loses its label after the first click.**
`bin/web/nova-evals.js:402-415`: `el()` appends a string argument as one text node (`bin/web/nova-core-base.js:82-87`), so `toggle.lastChild` is the entire `"<month> ▸"` text node. Line 415 replaces it with only `" ▾"`. After expanding, the button shows just an arrow: the month name (or “Ohne Monat”) and the accessible name are gone, which defeats the purpose of labelled, collapsible month groups. The green tests check `aria-expanded`, row visibility, and month-row text, but never the toggle label after activation, so they cannot catch it.
**Required change:** create separate nodes, e.g. `var arrow = el('span', {}, ' ' + (isOpen ? '▾' : '▸')); var toggle = el('button', {...}, label, arrow);`, and update only `arrow.textContent` in the click handler (this also preserves the boxed `tr('Ohne Monat')` i18n node). Add an assertion in `test_cost_months_group_package_rows_and_collapse` that the toggle still contains `2026-11` after both expand and collapse.

**Medium 2 — Access-security spacing criterion has no verification evidence.**
`bin/web/nova.css:667-671` is the only change for this criterion; no test in `tests/browser/test_settings_ui.py` (or elsewhere) references `.nv-access-network`, “Dashboard neu starten”, or “Netzwerk (erweitert)”, and no focused visual check is recorded in the evidence supplied with the package. Unlike criteria 1 and 7, this purely visual fix is untested, so an ineffective or excessive margin would pass the package.
**Required change:** add a focused browser geometry assertion in the access-security settings tests comparing the bottom of the restart-actions row with the top of the `.nv-access-network` block (expected gap ≥ `var(--nv-space-3)`), or record a concrete, reproducible check of that spacing as acceptance evidence.

## Optional suggestions (non-blocking)

- **Minor 1 — Live language switch misses two new strings.** `nova-evals.js:405` concatenates `tr('Ohne Monat') + ' ' + arrow` and `nova-project-list.js:100` concatenates `tr('GitHub-Issue öffnen') + ' #' + number`; concatenation drops the `__i18n` box, so `retranslateDOM()` (`nova-core-shell.js:578-597`) cannot translate these nodes in place. Both dictionaries are complete (`nova-evals.js:995,1053`; `nova-project-list.js:502,510`), so a fresh render is correct. Suggestion: pass the boxed `tr()` result as a separate `el()` child and use `setAttrTx`-style boxed attributes for `aria-label`/`title`.
- **Minor 2 — Expand state leaks across projects.** `nova-evals.js:255` keeps `expandedMonths` keyed only by month string for the whole view lifetime; expanding “2026-11” in one project leaves the same month expanded in another, weakening the documented “collapsed by default”. Suggestion: clear the map when the project changes or key it by project + month.
- **Minor 3 — Toggle/container association.** The toggles at `nova-evals.js:402-406` expose `aria-expanded` but no `aria-controls` pointing at their `div[data-nv-cost-month-rows]`. Suggestion: assign the rows container an id and link it with `aria-controls`.

## Reviewed revision and limits

- Reviewed: branch `feature/m0p/gh-275`, base commit `e01f496`, all uncommitted working-tree changes (5 production JS/CSS, 8 browser test modules, `docs/import-manifest.json`, `docs/handbuch.md`, four `docs/features/current/*.md`). `TICKET-GH-275.json` was excluded as instructed; `docs/features/GH-275.md` and the review record are still pending by design.
- Supplied check output (not re-run by me): `verify.sh quick` exit 0 (111 manifest files OK, syntax OK, no secrets), `verify.sh package` exit 0, `verify.sh full` `BASELINE-OK` exit 0 (3488 tests; 98/104 modules passed with the 6 known baseline modules; no baseline entry changed); focused browser cases red-before/green-after per tester/coder.
- I did not run the full suite, browser suites, or any gate command, and did not modify files. Findings are based on source/diff inspection plus verification of backend data shapes (`vibe_services.project_detail`, `vibe_projects._ticket_row`, `vibe_github.read_config/status`) and `el()`/`retranslateDOM()` semantics. Trillium documentation state was not part of the supplied change set and was not verified.

Verdict: CHANGES REQUIRED
