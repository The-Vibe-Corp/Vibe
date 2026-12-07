# Review Report — GH-264 „Move model list"

**Scope reviewed.** Assigned work package GH-264 („Move model list“): relocation of
the model list from the Nova Settings into the new **Modelle** tab (`#/models`) of
the **Agenten & Teams** view. Package worktree `vibe-GH-264-aoukgm8g`,
branch `feature/m0p/gh-264`, inspected revision: uncommitted change set on top of
`75facf9` (staged rename `nova-settings-models.js -> nova-models.js`, unstaged
modifications; no commit performed by the reviewer).

**Outcome and revision.** Review round 1 against the uncommitted GH-264 change set.
Read-only review: no code, tests, scripts, configuration, lockfiles, generated
artifacts, Git state, dependencies or shared systems were modified, and no fix was
applied (requested fixes are reported, not applied).

**Scope and expansions.** Assigned scope: `bin/web/nova-agents.js`, `bin/web/nova-core-shell.js`,
`bin/web/nova-models.js`, `bin/web/nova-settings-base.js`, `bin/web/nova-settings.js`,
`bin/web/nova.css`, `src/vibe/vibe_web.py`, `scripts/setup-vibe.py`, docs
(`docs/features/current/agents-models.md`, `docs/features/current/ui-shell.md`,
`docs/import-manifest.json`, `docs/features/GH-264.md`). Tests were out of the
reviewer’s write scope. Reading was widened only to directly coupled shared surfaces
needed for evidence: `bin/web/nova-core-base.js`, `bin/web/nova-core-shell.js`,
`bin/web/nova-widgets.js`, `bin/web/nova-settings-teams.js` and the `/api/agents`
handlers in `src/vibe/vibe_web.py`. No repository-wide scan, no new project map, no
full CI run.

**Acceptance criteria from ticket and living docs.** Model list lives in the
Agents & Teams `Modelle` tab behind the `models` feature flag; behaviour (data source,
refresh, quick filters, configured filter, detail view) stays the same; existing
agents/teams views are not altered beyond gaining the conditional third tab.

## Prioritized findings

**Required — confirmed in assigned scope (recommended action; not applied by reviewer).**

1. **F-264-1 — Discarded `GET /api/agents` in the Settings view (leftover
   „Synchronisationspunkt“).**
   - Priority: High (confirmed cleanup; behaviour-preserving).
   - Revision: uncommitted GH-264 change set.
   - Path / symbol: `bin/web/nova-settings-base.js` — `NV.views.settings` lines ~177–183
     (`try { await api('/api/agents'); } catch …` with the GH-264 comment).
   - Observation: confirmed. The models loader entry and `fillModels` consumer were
     removed, so the response is discarded; the comment still claims a role as
     synchronisation point. Supporting evidence: feature flags are synchronous through
     `NV.settings` (`bin/web/nova-core-base.js` `featureMap`/`NV.feature`, lines ~545–554),
     the server-side GET is read-only
     (`src/vibe/vibe_web.py` GET `/api/agents` → `agents_info`; POST branch only acts on
     `refresh_models`), and no test asserts this fetch (grep over settings/quick-filters/
     teams/agents browser tests).
   - Affected behaviour / contract / maintenance task: dead network round per Settings
     render plus misleading comment; no functional defect.
   - Smallest recommended action: delete the await/catch block (and its comment) in
     `NV.views.settings`; keep the render-stale guard.
   - Validation: `bash scripts/verify.sh quick` + focused settings, models and
     quick-filter suites (all green before the change; none asserted the fetch).
   - Confidence: confirmed. Approval needed: coder + tester for the follow-up fix.

**Optional suggestions (minor, non-blocking).**

2. **F-264-2 — Model-detail helpers and translation ownership partly live in the
   settings module family.** `bin/web/nova-settings-base.js` still carries the stale
   section header comment `/* 7. Modelle */` and the helpers `nvMval` / `nvMsrc` / `nvAssert`
   exported through the settings ES-module bridge, consumed only by `bin/web/nova-models.js`.
   Model-related i18n keys are also registered from `bin/web/nova-settings-mcp.js`.
   - Priority: Medium (architecture / maintenance).
   - Recommended action: move the model helpers into the models module (or a shared
     models module) and narrow bridge exports; relocate stray model i18n keys.
   - Not behaviour-changing; not applied by reviewer.

3. **F-264-3 — Error-handling surfaces for the model list differ between initial load
   and refresh** (`bin/web/nova-models.js`: initial load writes `models_error` and renders
   the inline empty-state error; refresh toasts and returns early without touching data).
   - Priority: Low (maintenability, both paths are covered and green).
   - Recommended action: unify state handling; not a defect.

4. **F-264-4 — Redundant CSS rules for the new models view** (`bin/web/nova.css` lines
   ~1819–1822): `div[data-nv-models-view] { width: 100% }` is redundant to flex stretch;
   the margin overrides are partly redundant with the `.nv-stack` gap. Low.

5. **F-264-5 — Minor duplication** in `bin/web/nova-agents.js` between the models and
   teams branches of `NV.views.agents` (bell-refresh pattern). Low / style.

**Negative checks (no finding).** `bin/web/nova-models.js`: read-through found no unused
locals/parameters in the new view; refresh logic is a relocation with one intentional
delta (`details.open = true` dropped because the tab is always visible). `bin/web/nova-agents.js`:
new parameters are used; tab fallback verified against green tests. `bin/web/nova.css`:
new selectors are scoped to `div[data-nv-models-view]`; no collision with the agents
toolbar/table styles. i18n: keys used by the models view resolve via base dictionaries and
`VIBE_I18N.extend` blocks (fallback to default language present).

## Checks and gaps

- `bash scripts/verify.sh quick` → **OK (exit 0)**: import-manifest 108 files match,
  syntax OK, no secrets, quick successfully.
- Focused browser tests (all green):
  - `python3 -m unittest tests.browser.test_models_ui` → 19 tests OK.
  - `python3 -m unittest tests.browser.test_quick_filters_ui` → 10 tests OK.
  - `python3 -m unittest tests.browser.test_settings_ui.SettingsStructureTest` → 4 tests OK.
  - `python3 -m unittest tests.browser.test_teams_ui.TeamsBrowserTest.test_agents_view_has_tab_bar_and_agents_tab_is_default`
    and `...TeamsBrowserTest.test_models_tab_appears_only_with_the_models_feature` → 2 tests OK.
  - `python3 -m unittest tests.browser.test_agents_ui.TabNavigationTest` → 1 test OK.
- Supporting unit checks: `python3 -m unittest tests.unit.test_setup_vibe tests.unit.test_install_lifecycle`
  → 148 tests OK (import-manifest / install lifecycle scope).
- Not run by reviewer: `scripts/verify.sh full` and broader browser modules (outside the
  focused mandate). Gap: `scripts/check-syntax.py` covers Python/Bash/JSON only, so JS
  syntax was exercised through the green browser suites instead.

## Documentation reference / persistence

- `docs/features/GH-264.md`, `docs/features/current/agents-models.md`,
  `docs/features/current/ui-shell.md`, `docs/import-manifest.json` (GH-264 entry added by
  the package; quick-check confirmed consistency).
- Review record persisted at `docs/reviews/GH-264-review-1.md` (authorized destination).
- Trilium: note `7tP3budCuYMK` („GH-264 Modellliste in Agenten & Teams verschieben“,
  parent „Features“) — realized scope documented in German; review addendum appended during
  this review (write status: completed).

## Recommended actions

1. Required (from F-264-1): remove the discarded `await api('/api/agents')` block in
   `NV.views.settings`; rerun affected focused checks and obtain focused re-review.
2. Optional: F-264-2 … F-264-5 as listed above.

Verdict: CHANGES REQUIRED
