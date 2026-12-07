# Review Report — GH-258 "Rework component for model selection"

**Scope reviewed.** Independent read-only review of the uncommitted change set in `/home/nutzer/vibe-logs/worktrees/vibe-GH-258-je3h63b2` (branch `feature/m0p/gh-258`, start commit `134f8b15`). I inspected the complete tracked diff (`git diff 134f8b15` — exactly the 11 listed files), confirmed both new untracked files exist (`tests/browser/test_model_picker_ui.py` with 14 tests, `docs/features/GH-258.md`), and read in full: the new `NV.modelPicker`/`NV.modelCombobox` code and the reworked `NV.combobox` (nova-widgets.js:325-1000), the CSS additions (nova.css:1082-1203) and surrounding base rules, i18n.js, all four model call sites (nova-agents.js:407, 661; nova-settings-teams.js:345, 415) plus the remaining `NV.combobox` callers (nova-project-status.js:280, nova-project-list.js:61), all three changed test files, both docs, and the manifest diff.

**Verification limits.** This reviewer session was denied shell execution for tests and hash tools (`python3 -m unittest …`, `sha256sum`, `git status`, `git clean -nd` all permission-rejected), so I could not independently re-run the browser tests or recompute manifest hashes. I relied on the supplied evidence (red/green phases, quick/package/full exit 0) and verified plausibility statically: per `docs/features/current/verification.md:15-17`, `VERIFY_QUICK` runs `check-import-manifest.py` + syntax + secrets, so the supplied exit-0 quick/package runs do validate the refreshed manifest bytes/SHA-256 against the final working tree. Untracked-file enumeration beyond the two claimed new files was not possible; no missing piece was indicated by any reference I could follow.

## Acceptance criteria

| Criterion | Status | Location / evidence |
|---|---|---|
| Styled dropdown, always wide enough to read model names | PASS | nova.css:1086-1104 (`width: min(56rem, 94vw)`, wrapping options :1181-1185, sidebar clamp); test_model_picker_ui.py:777-810 (390px: panel ≥ input width, no clipped option `scrollWidth > clientWidth`, page overflow ≤ 2px) |
| Visible field is full-text search | PASS | nova-widgets.js:817-820, 927-933; tests test_full_text_search_filters_case_insensitively (:396-422), test_model_combobox_search_filters_the_options (test_quick_filters_ui.py:536), editor search at test_agents_ui.py:797-831 |
| 4 quick-filter boxes removed from the component | PASS | picker has none (nova-widgets.js:689-804); `NV.quickFilters` kept for the table (nova-widgets.js:235-242, nova-settings-models.js:45); 0 quick-filter elements asserted at picker mount (:389-393), wizard, editor, team overrides, general/explore |
| Component used at every model-selection site | PASS | Only 4 model call sites exist, all via `NV.modelCombobox` (grep); no other/native model select found in bin/web; hook assertions at all four real sites (test_agents_ui.py:620-632, 797-818; test_teams_ui.py:687-704, 843-859) |
| Optional: recent section (last 3, at start) | PASS | nova-widgets.js:753-762, 850-867, 715-727; tests :562-598 (order/current/unknown/search-hiding/document order) and :600-623 (persist, dedup, newest-first, limit 3) |
| Optional: provider filter left of the list | PASS | nova-widgets.js:764-797, 812-815, 915-923; test :480-545 (prefix derivation incl. "All", geometry left-of-list, aria-pressed, AND with search, absent for single provider/no slash :547-559) |
| No normalized-catalogue assumption | PASS | Picker consumes a flat id array only; provider grouping from raw id prefix; call sites pass flat lists; test :547-559 covers slash-less ids |

State/behavior checks from the focus list: open/close (focus/click/outside/Escape, tested :625-667), blank option first + resets value (tested :424-440), keyboard ArrowDown/Enter/Escape (tested; ArrowUp shares the clamp path), `data-nv-value`/`onchange`/`resolveDefault` hint through the picker (tested :442-478), regression fixes present in code and covered (`typing-after-Escape` nova-widgets.js:955-961 + test :669-704; provider-switch active row :921 + test :732-775), localStorage read/write wrapped in try/catch (:704-727), multiple pickers safe per-instance (unique `NV_COMBOBOX_SEQUENCE` ids; the teams stepModels flow renders several pickers at once and the pre-existing passing teams tests exercise them). No weakened assertions found: removed quick-filter expectations correspond exactly to removed behavior; the GH-131 table suite (7 tests) is intact.

## Findings

**Blocker/Major: none.**

**Minor (suggestions, non-blocking):**
1. docs/features/GH-258.md:90-104 — the counts don't add up: green phase "11/11", final "14/14" with "two new tests were red before the fixes" (11+2=13≠14; three tests were added: typing-after-escape, typing-after-outside-click, provider-switch). Correct the arithmetic when recording post-review edits.
2. bin/web/i18n.js:33,55 — "Anbieter" is added to the extend blocks although it already exists with identical values in i18n-en-1.js:387 / i18n-de-1.js:386. Harmless duplicate; may be dropped for consistency.
3. nova-widgets.js:822-831 — recent rows carry `role="option"`/`aria-selected` in a plain `ul` without `role="listbox"`, outside the input's `aria-controls`, and are not keyboard-reachable (Enter/arrows address only `mainRows`). ARIA/keyboard polish only.
4. nova.css:1086-1093 — on mid-size desktop viewports (~<1200px) a left-anchored 56rem panel can overflow the right viewport edge (page horizontal scroll); the tested 390px case is clean and the sidebar is clamped, but the CSS comment "bleibt im Viewport" slightly overclaims. Consider a right-edge clamp for main-area pickers.
5. localStorage-failure behavior and provider-filter persistence across close/open are implemented but not covered by dedicated tests (code inspection confirms the try/catch safety; persistence is reasonable session-level behavior).

**Open questions:** none blocking.

**Summary of remaining work:** none required for handoff; the five findings above are optional improvements. Recommendation: proceed.

Verdict: PASS
