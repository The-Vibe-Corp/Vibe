# Review Report — GH-264 "Move model list", Round 2 (focused re-review)

**Scope reviewed.** Focused verification of the two corrections from round 1 in the assigned worktree on `feature/m0p/gh-264` against start commit `75facf9`. I inspected `git status --short` and `git diff HEAD` for all affected files (`docs/handbuch.md`, `docs/MODELS.md`, `docs/AGENTS.md`, `bin/web/nova-models.js`, `docs/import-manifest.json`), re-read the relevant sections, and re-ran targeted content searches. Read-only: no files, Git state, or shared systems were modified; no tests were executed by me.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 2 (optional, non-blocking).

## Disposition of round-1 findings

| Round-1 finding | Status | Direct evidence inspected |
|---|---|---|
| **[Medium, required] 1. Current user-facing documentation still described the removed Settings model section and omitted the new Models tab** | **FIXED** | `docs/handbuch.md`: header table now attributes the catalogue to Agents & Teams (with feature switch) and removes "Modelle" from Settings; `:190` says "sieben Bereiche"; the "Modelle … aufklappbar" row is deleted; the "Agenten, Modelle und Teams" section now names the **Modelle** tab (`#/models`), the `models` feature gate, the refresh button in the toolbar, quick filters, the configured-only filter and the table. `docs/MODELS.md:28-30` now points to the model-list toolbar in the Models tab of Agents & Teams. `docs/AGENTS.md`, "Managing teams", now lists the conditional Models tab with the catalogue. A re-scan of current docs found no remaining "settings model list"/"acht Bereiche" statements; the remaining matches are historical ticket records (`F34.md`, `GH-130.md`, `GH-131.md`, `GH-261.md`) that the package deliberately leaves unchanged. |
| **[Minor, optional] 2. Global exports of `nvMval` / `nvMsrc` / `nvAssert`** | **FIXED** | `bin/web/nova-models.js` now ends with `export { nvModelsView };` and `Object.assign(window, { nvModelsView });`. The three helpers remain module-private; a repo-wide search finds them only inside `nova-models.js` (plus prose references in the round-1 review and the delivery record). `docs/import-manifest.json` changes the entry for `bin/web/nova-models.js` from 10062/old hash to 10010/`a2011cd0…`; the 52-byte reduction matches exactly the two shortened export lines. |

No new required issue was introduced by the corrections. The doc edits contain no secrets or absolute personal home paths.

## Acceptance criteria — updated status

All eight criteria from round 1 are now supported. In particular, **criterion 7 ("Living documentation consistent") changed from FAIL to PASS**, and criterion 8 (hygiene) remains PASS with the new doc text inspected. Criteria 1–6 (route and feature gate, model view and behaviour, Settings cleanup, rename/manifest, unchanged agents/teams content, preserved functionality and unweakened tests) were re-confirmed against the unchanged diff and remain PASS.

## Verification evidence

- **Supplied by the orchestrator, not re-executed by me:** `bash scripts/verify.sh quick` → exit 0 (108 manifest files, syntax, secrets); `tests.browser.test_models_ui` → 19/19 OK; the grep for `nvMval|nvMsrc|nvAssert` restricted to `bin/src/tests`; and the earlier `verify.sh full` → exit 0 / BASELINE-OK (3404 tests, 93/100 modules, seven known baseline modules).
- **Inspected directly by me:** all five changed files' diffs, the corrected doc sections in full, the narrowed ES-module bridge, the manifest byte/hash delta, and the repo-wide helper/phrase searches.
- I did not rerun `verify.sh full` after the corrections. The change scope is documentation plus removal of three unused `window` exports; no runtime code path changed, and the supplied focused browser suite and quick check cover the touched files.

## Optional suggestions (non-blocking)

1. **[Minor]** `docs/features/GH-264.md` records the code-hygiene pass but does not explicitly note the two post-review corrections. Adding a brief line to its "Code hygiene" or "Verification" section would satisfy the convention to record post-review edits in the delivery record.
2. **[Minor]** The comment above the bridge in `bin/web/nova-models.js` ("publish the shared script globals for other files") now describes a single export; rewording it to reflect the narrowed bridge would avoid a small staleness.

Neither affects acceptance; PASS is not blocked.

Verdict: PASS
