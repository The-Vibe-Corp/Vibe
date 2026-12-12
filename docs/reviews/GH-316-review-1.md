## Independent Review — GH-316 (onboarding development folder)

Reviewer: code-reviewer (independent, read-only) · Worktree: `vibe-GH-316-c74ds_0i` · Start commit: `309f351` · Date: 2026-12-12

### Summary
I inspected the complete change set named by the orchestrator (working-tree files vs. start commit `309f351`) using read-only tools, including all new/changed source, UI, tests, and documentation. The ticket is fully implemented: the effective default is removable only when another root can take over, promotion is persisted in `<state>/vibe.json`, a confirmation warns before removal, nothing on disk is deleted, missing folders can be created and added, and a read-only filesystem browser lets the user choose a folder. Path validation, realpath dedup, optimistic-concurrency writes, error codes, i18n parity, and documentation are in place.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Low 0 · Optional 1

### Acceptance criteria

| # | Criterion | Status | Location & evidence |
|---|---|---|---|
| 1 | Default removable only with a further root; warning; no deletion | PASS | `vibe_projects.py:514-545` (`root_remove`, `workspace_not_removable` at `:534-537`), `vibe_web.py:2729-2765`; UI `nova-setup.js:2554-2581` (remove button only when `total>1`), `:2592-2604` (`NV.confirmView`). Unit: `test_removing_the_default_workspace_is_rejected` (`test_onboarding_api.py:157-168`), `test_removing_default_with_another_root_promotes_it_and_keeps_files` (`:347-382`). Browser: `test_default_folder_can_be_removed_and_other_becomes_default` (`test_setup_on4_ui.py:303-382`) asserts warning text, cancel, confirm, and unchanged checksums. |
| 2 | Other root becomes default automatically | PASS | `vibe_projects.py:89-120` (`workspace_override`/`default_workspace`/`roots`), `:538-540` (promotion), `vibe_services.py:445-464` (`fixed`), `vibe_setup.py:361-378`, `vibe_cli.py:1157`, `vibe_git.py:148`, `vibe_web.py:2708`. Unit tests `:426-452`, `:454-484`. |
| 3 | No files deleted; only Vibe config written | PASS | `root_remove` → `roots_save` (`:548-560`) only writes `vibe.json`; `list_dir` is read-only, `make_dir` uses `os.makedirs(..., exist_ok=True)`. SHA-256 equality asserted in `test_onboarding_api.py:188-213`, `:347-382`, `:384-424` and browser `:154-189`, `:378-379`, `:427-502`. |
| 4 | New folders can be created and added | PASS | `vibe_projects.py:609-630` (`make_dir`), `vibe_web.py:2767-2786` (`POST /api/fs`), `nova-setup.js:2687-2725`, `:2931-2967`; tests `test_mkdir_creates_missing_parents_and_is_idempotent` (`:591-613`), `test_missing_folder_path_can_be_created_and_added` (browser `:466-502`). |
| 5 | Filesystem browser (dirs only, limit, unreadable, codes) | PASS | `vibe_projects.py:568-606` (`list_dir`, 500-entry limit, `hidden`, `parent`, `home`), `vibe_web.py:1883-1890`, `nova-setup.js:2651-2788`; tests `:508-589` (sorting, truncation, `path_not_found`/`path_not_directory`/`path_unreadable`), browser `:384-425`. |
| 6 | Path validation, symlinks, realpath dedup, TOCTOU | PASS | `_real()` `:68-70`, `_root_too_broad()` `:480-483`, `_root_input()` `:472-477`, dedup in `roots()` `:108-120`, `root_add/root_remove` use `expected` digest (`:507-509`, `:524-525`, `:548-560`). `ConcurrentChangeError` subclasses `ValueError` (`vibe_storage.py:110`) so `_post_roots` (`:2762`) handles it. Rejection tests `:107-168`, `:615-641`. |
| 7 | Regressions: setup probe, CLI/web new, i18n, 390 px | PASS | Probe `vibe_setup.py:361-378`; i18n maps embedded in `nova-setup.js:3710-3743` / `:4008-4041`; CSS `nova.css:3252-3451`; browser layout `test_setup_on4_ui.py:801-817`. Supplied evidence: 369 regression + 21 i18n tests OK, quick/package exit 0. |
| 8 | Documentation | PASS | `docs/features/GH-316.md`, `docs/features/current/projects.md:10-27`, `docs/handbuch.md:173-175`, `docs/baseline.md:216-217,280-281`, `docs/import-manifest.json:2-17`. Trilium note `2m2jKxOjukyl` (German) documents scope and a how-to. |

### Findings

**Required fixes:** none.

**Optional suggestions (non-blocking):**
- `tests/browser/test_setup_on4_ui.py:804-817` — the 390 px layout test opens the workspace panel but never the filesystem browser. The new browser CSS (`nova.css:3302-3388`) is therefore not explicitly covered at 390 px with the browser expanded. Adding a subcase that opens `[data-nv-workspace-browse]` at 390 px and calls `assert_no_horizontal_scroll` would lock in the new controls' responsive behavior.

### Reviewed revision and verification limits
- Reviewed change set: `git` base `309f351`; files: `vibe_projects.py`, `vibe_services.py`, `vibe_web.py`, `vibe_setup.py`, `vibe_cli.py`, `vibe_git.py`, `nova-setup.js`, `nova.css`, `test_onboarding_api.py`, `test_setup_on4_ui.py`, `docs/baseline.md`, `docs/handbuch.md`, `docs/features/current/projects.md`, `docs/import-manifest.json`, new `docs/features/GH-316.md`.
- Shell/Git execution was permission-denied in the reviewer session, so tests, `ruff`, and `git diff` could not be re-run independently; the review inspected the named files directly and relied on the supplied check output (24 + 15 + 369 + 21 OK; quick/package exit 0; full exit 7 with the two new regressions fixed and the three documented baseline modules remaining). Trilium documentation was verified read-only via MCP.

Verdict: PASS
