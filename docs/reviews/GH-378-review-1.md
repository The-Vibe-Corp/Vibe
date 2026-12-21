# Independent Review — GH-378 (round 1)

## Summary

The change set fully implements the requested folder choice for the first project in the Finish step. The decisive product-owner answer (default folder, not "last added", applied everywhere) is implemented in the web layer, API, CLI and frontend, and — critically — is documented as an explicit **Decision** in the feature doc, including the question ID. Coverage from the tester's unit and browser tests exercises the intended behavior, including the default-vs-last-added distinction. All required evidence (manifest, living docs, i18n, baseline entry) is present and the supplied `verify.sh quick` run is green.

No Critical, High or Medium finding remains. I found only minor documentation/suggestion items.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 3 (2 optional suggestions + 1 documentation-accuracy note) · Required fixes 0.

## Reviewed revision / change set

- Worktree `vibe-GH-378-b1q0q6lm`, branch `feature/m0p/gh-378`, no commit yet; complete working-tree diff against start commit `469b114`.
- Inspected all 11 modified files plus the new untracked file `docs/features/GH-378.md`. `TICKET-GH-378.json` is runtime state (gitignored, not in diff) — correctly excluded. No secrets or unrelated files in the change set; no scope creep (e.g. `vibe_cli_usage.py` intentionally unchanged, no new CLI flag).
- Verification limits: I could not independently re-run the configured gates (only `git`/read tools are permitted for me), so I rely on the supplied check outputs for command results and hashes. I verified source, assertions, docs and manifest structure by inspection.

## Acceptance criteria

1. **Without a selection, the project lands in the standard development folder (`default_workspace()`), everywhere (web + CLI), not the last-added root** — PASS.
   - `src/vibe/vibe_web.py:2799-2846`: `folder` absent/empty/blank/non-string → `base = vibe_projects.default_workspace()`; the comment explicitly states this holds even when another root was added last. `base` is forwarded via `vibe_services.capture(vibe.cmd_new, …, folder=base)`.
   - `src/vibe/vibe_cli.py:1161-1164`: same fallback.
   - Frontend `bin/web/nova-setup.js:4054-4085`: the `fixed:true` root is preselected; no `folder` is sent when the root list is unavailable.
   - Verification: `tests/unit/test_onboarding_api.py:375` (`test_without_a_usable_folder_the_project_lands_in_the_default_folder`, 5 variants incl. int/list) and `tests/browser/test_setup_on4_ui.py:892` (`test_project_form_preselects_the_default_folder_and_creates_there_untouched`) assert the project lands in `self.root`, not the sample root.

2. **Deviation from the ticket acceptance sentence is documented as a Decision in `docs/features/GH-378.md`** — PASS.
   - `docs/features/GH-378.md:62-80` — `## Decisions`, first bullet explicitly names the ticket text ("last added development folder"), the product-owner decision, question `qabe066a0b3b4`, `fixed:true` / `vibe_projects.default_workspace()`, and that it applies "web form, API, and CLI". Also propagated to `docs/features/current/projects.md`, `ui-shell.md` and `docs/baseline.md`.

3. **Selected folder is honored; project created there** — PASS.
   - API: `vibe_web.py:2801-2838, 2839-2845` — `expanduser`/`abspath`, `realpath` comparison against `vibe_projects.roots()`, then `project_exists` and creation against `<folder>/<name>`.
   - Frontend: `nova-setup.js:4086-4097, 4123-4127` sends `folder` from the select; `nvSetupErrorInfo` (`:608-620`) merges `params.path` so `{{path}}` templates render.
   - Verification: `test_onboarding_api.py:322` (selected root, asserts absence in default), `:349` (`~` expansion), `test_setup_on4_ui.py:930` (asserts POST body `folder == sample` and creation there), `:974` (roots aborted → no select, still creates in default).

4. **Error codes / ordering / response shape** — PASS.
   - `vibe_web.py:2803-2837` implements the required order `path_not_found` → `path_not_directory` → `folder_not_root`, each HTTP 400 with `error.code`, `error.message` and `params.path`. This matches the established shape used by `_post_roots` (`vibe_web.py:2894`) and is correctly merged into the envelope by `do_POST` (`vibe_web.py:1834-1840`).
   - Verification: `test_onboarding_api.py:410` (`path_not_found`), `:427` (`folder_not_root`), `:445` (`path_not_directory`, incl. `params.path` and unchanged file), `:479` (`project_exists` per-folder). The file case also implicitly pins the `path_not_directory` before `folder_not_root` ordering.

5. **CLI contract: `cmd_new(folder=None)` only normalizes + `os.makedirs`, no root/existence check; documented accordingly** — PASS.
   - `vibe_cli.py:1152-1164, 1184`. Docs `GH-378.md:32-37, 77-80` and `projects.md` correctly describe the permissive internal entry point and that the web layer owns validation. Verification: `test_project_management.py:1927-1977` (`CmdNewFolderTest`, 5 cases), including the non-registered folder succeeding and name existing only in default being free in the chosen folder.

6. **i18n DE/EN and manifest** — PASS.
   - New label `Projektordner` and `folder_not_root` text added in both `VIBE_I18N.extend` blocks (`nova-setup.js:4903-4913, 5299-5309`); `path_not_found`/`path_not_directory` templates pre-exist at `:4885/:4898` and `:5281/:5294` and are mapped in `NV_PROJECT_ERRORS` (`:255-257`). All three codes resolve through `nvSetupErrorMessage` (`tr(code, params)`).
   - `docs/import-manifest.json` has a GH-378 entry listing all 12 changed files and updated bytes/sha256 for the three tracked program files; only program files are hash-tracked (confirmed by `grep`, matching the rule). Supplied `check-import-manifest.py` exit 0 (137 files) is consistent.

7. **Project rules (smallest change, tester-only test edits, no secrets, docs current)** — PASS. Change set is focused; all test edits are additive coverage by the tester; no unrelated edits; ticket/runtime file excluded.

## Findings

### Required fixes
None.

### Optional suggestions / notes (do not block)

1. **Minor (documentation accuracy)** — `docs/features/GH-378.md:84-88` states "`NewProjectFolderTest` — 6 tests OK" and "`CmdNewFolderTest` — 4 tests OK", but the current classes contain **7** and **5** test methods respectively (`test_onboarding_api.py:322,349,375,410,427,445,479`; `test_project_management.py:1927,1942,1954,1965,1977`). The enumerations omit `path_not_directory` and `test_cmd_new_creates_a_missing_folder_hierarchy`. This looks like the residue of the already-raised "test numbers" finding (F-6): the reported result is accurate but understated. Recommended correction: change `6 → 7` (add `path_not_directory` to the list) and `4 → 5`. Functional evidence is unaffected.

2. **Minor (suggestion)** — `tests/unit/test_onboarding_api.py:410,427` (`assert_folder_rejection`) checks `error.code` and message fragments for `path_not_found`/`folder_not_root` but not `params.path`; only the `path_not_directory` case (`:445`) asserts `params.path`. Since the frontend `path_not_found` template uses `{{path}}`, adding a `params.path` assertion for that code would guard the rendering contract. The implementation already sets it in all three branches, so this is coverage hardening only.

3. **Minor (suggestion)** — Triple path normalization (`expanduser`/`abspath`/`realpath` in `vibe_web.py:2802,2825`, `vibe_projects._real`, and `vibe_cli.py:1163`) is deliberate and behaviorally idempotent; the CLI re-normalization is pinned by tests. Leave as-is unless a cleanup is desired — not a blocker.

**Verification note:** The single failure in `tests.browser.test_setup_on4_ui` (`test_project_guide_save_writes_spec_and_stays_on_finish`, at `:1111`) is a pre-existing, unchanged test outside the three new cases; it passed on isolated repeat per the supplied evidence, and the authoritative `quick` gate is green. I found no entry documenting this specific flake in `docs/verification-baselines.md` or `docs/known-issues.md`, so its "known flake" classification rests on the repeat result rather than recorded baseline evidence. This does not block the change; if the classification should be durable, record the observation in `known-issues.md`. I could not re-run the browser suite myself.

Verdict: PASS
