# Review GH-275 — Runde 2 (fokussierte Nachprüfung)

## Focused re-review — GH-275 (post-fix)

### Summary

The updated working tree was inspected (`git diff e01f496` for `bin/web`, `tests/browser`, and `docs`); the file set is unchanged from the original review, with localized edits in `nova-evals.js`, `nova-project-list.js`, two browser test modules, and the manifest. All previously reported findings are resolved. No new Critical, High, or Medium issue was introduced.

### Resolution of prior findings

- **Medium 1 — toggle label lost on activation: RESOLVED.** `bin/web/nova-evals.js:389-420` now builds `span.nv-cost-month-toggle-label` with `label` as its own `el()` child (so the boxed `tr('Ohne Monat')` keeps its `__i18n` marker), a separate `aria-hidden` arrow span, and only mutates `arrow.textContent` on click. `tests/browser/test_activity_ui.py:2138-2141,2155-2158` assert `toggle.inner_text()` still contains `2026-11` after both expand and collapse; `:2210-2213,2217-2220` do the same for „Ohne Monat“. These assertions directly pin the reported symptom and were red before the fix per the supplied evidence.
- **Medium 2 — missing evidence for access spacing: RESOLVED.** `tests/browser/test_settings_ui.py:4918-4959` (`AccessSectionTest.test_restart_actions_clear_the_network_details_section`) measures the `.nv-form-actions` row around `button[data-nv-action='dashboard-restart']` against `details.nv-access-network` and requires a gap ≥ 8 px (supplied measurement 10.76 px, OK). The DOM order in `nova-settings-base.js:862` (`…, pending, restartFoot, network, error`) confirms the measured gap is the intended `margin-top` on `.nv-access-network` (`nova.css:667-671`).
- **Minor 1 — i18n box loss on GitHub link label: RESOLVED.** `nova-project-list.js:98-103` uses `setAttrTxVars(anchor, 'aria-label'/'title', 'GitHub-Issue öffnen #{{number}}', {number})`; the helper (`nova-core-base.js:115-119`) preserves key + vars for `retranslateDOM()`, the templated key is present in both dictionaries (`:506,510`), and `i18n-core.js:37-40` substitutes `{{number}}`.
- **Minor 2 — expand state leaking across projects: RESOLVED.** `nova-evals.js:255,389-401` keys `expandedMonths` by `name + '\u0000' + key`, so each project/month starts collapsed independently.
- **Minor 3 — missing toggle/container association: RESOLVED.** `nova-evals.js:400-407` assigns a unique `id` (`monthRowSeq`) to each `div[data-nv-cost-month-rows]` and sets `aria-controls` on the toggle; the arrow is `aria-hidden`, leaving the label as the accessible name.

### Regression check

The cost month row still emits the same five `[data-nv-cost-month-field]` values, grouping/default-collapse/ordering semantics are unchanged, and the empty-detail fallback is intact. The GitHub anchor keeps `href`/`target`/`rel` and the `stopPropagation()` handler. No stale references to removed gate hooks remain in production code. Manifest entries for both edited JS files were refreshed (`nova-evals.js` 44,579 bytes; `nova-project-list.js` 21,578 bytes).

### Verification limits

I did not re-run any gate or browser suite; I relied on the supplied results (CostsOverviewUiTest 10 OK, GitHub-link tests 2 OK, CostsTest expand 1 OK, new access-spacing test OK, 319 focused unit tests OK, `verify.sh quick` exit 0) and on source/diff inspection. Full gate was `BASELINE-OK` before these narrow fixes; no second full run was authorized.

Verdict: PASS
