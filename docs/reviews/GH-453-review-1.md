# GH-453 Review 1

## Scope

Reviewed the GH-453 worktree state in `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-453-qbmu_4uu` (branch `feature/m0p/gh-453`, base `28e6d81e9cafa95945115c8827838c0915ed7ccc`) by reading `TICKET-GH-453.json`, `AGENTS.md`, the listed changed/new files, and the relevant living docs (`docs/features/current/projects.md`, `docs/features/current/ui-shell.md`, `docs/features/README.md`, `docs/features/GH-453.md`). I also cross-checked key markers with read-only searches. I did not edit files.

Tooling limitation (evidence boundary): this runtime did not expose a shell/git-diff tool, so I could not execute `git diff` myself. I verified the actual working-tree contents of all listed files and the new feature record; the change list and observed verification commands/results below are taken from the supplied run report.

## Acceptance criteria

- **Own development folder preselected in “Neues Projekt” and setup “Fertig”: PASS (code + tests present).**
  - `src/vibe/vibe_services.py:452-487` extends `roots_info()` to return `path`, `fixed`, `projects`, `vibe_workspace` (realpath compare against configured Vibe workspace), and `preferred`. It marks exactly one row preferred: the last non-Vibe-workspace root, else the Vibe workspace.
  - `bin/web/nova-home.js:263-305,315,340-342` builds a folder select from `/api/roots`, preselects `row.preferred` (fallback fixed/first), keeps the selection on successful create, and sends `folder` when a root is selected.
  - `bin/web/nova-setup.js:4392-4457,4481-4484,4495` does the same in the finish-step first-project form (`projectFolderDraft` initialized to preferred, fallback to fixed/first; sent as `folder`; reset after successful create).
  - Browser coverage for the required preselection exists: `tests/browser/test_setup_on4_ui.py:920-972` (`test_project_form_preselects_the_dev_folder_and_creates_there_untouched`) and `tests/browser/test_home_ui.py:468-542` (`test_new_project_form_preselects_dev_folder_and_warns_only_for_workspace`) both assert a dev folder is preselected over the Vibe workspace and that the untouched create lands in the dev folder / sends its `folder`.

- **Visible warning when Vibe workspace is selected as target: PASS (code + tests present).**
  - Home: `bin/web/nova-home.js:264-279,305,323,342` renders `[data-nv-workspace-warning]` (`hidden`, `role="note"`, explanatory text) and toggles visibility on selection/change; visible when selected option is marked `data-vibe-workspace="true"`.
  - Setup: `bin/web/nova-setup.js:4396-4441,4456` renders the same warning inside the form and syncs it on load/change.
  - Styling is visible but unobtrusive: `bin/web/nova.css:743-749` adds `.nv-form-warning` (warn background/text, padding, radius).
  - Browser coverage asserts warning hidden for dev-folder preselection and visible when Vibe workspace is selected, including the “only workspace exists” case: `tests/browser/test_setup_on4_ui.py:953-998` and `tests/browser/test_home_ui.py:512-569`.

- **Browser test checks preselection with an existing development folder: PASS.**
  - Explicitly covered by the two tests named above (setup finish form and home new-project form). Both create/add a dev root, open the form, and assert `select.input_value()` is the dev folder before any manual change.

## API / contract / compatibility

- `GET /api/roots` row contract is additive and matches the requested shape: `path`, `fixed`, `projects`, `vibe_workspace`, `preferred` (`src/vibe/vibe_services.py:452-487`). `fixed` semantics remain “effective default workspace” (unchanged). `vibe_workspace` is based on configured Vibe workspace realpath, not stored workspace override.
- Unit coverage confirms the contract and edge cases: `tests/unit/test_onboarding_api.py:737-869` (exact key set including the two new booleans; exactly one preferred; last non-workspace dev root preferred; workspace-only preferred; stored workspace override is fixed but not `vibe_workspace`).
- Backward compatibility: additive JSON fields; frontend tolerates missing/unloadable roots by omitting the selector and falling back to server default (`bin/web/nova-setup.js:4392-4397,4481-4484`; `bin/web/nova-home.js:277-304,315`). No existing field removed/renamed.

## i18n / docs / manifest

- DE/EN strings registered for both new user-facing texts (`Projektordner`, workspace warning) in `bin/web/nova-home.js:441-455` and `bin/web/nova-setup.js:5328-5330,5761-5763`.
- Living docs updated consistently: `docs/features/current/projects.md:16-22,98-101` (root row fields + preferred preselection/warning behavior), `docs/features/current/ui-shell.md:171-181` (finish/home form behavior), `docs/features/README.md:243` links the record.
- Feature record `docs/features/GH-453.md` is present, scoped, and honestly notes selected evidence / no full-suite claim.
- `docs/import-manifest.json` workpackage entry (top, `GH-453`) lists the changed code/tests/docs and states the reason; the reported `verify.sh quick` pass supports manifest/hash integrity for this state.

## Risks / notes (non-blocking)

- I could not independently run `git diff` or the reported commands in this sandbox; assessment is based on direct file inspection plus the user-reported green checks.
- Reported verification (not re-run by me): red-before/green-after as stated; `python3 -m unittest tests.unit.test_onboarding_api.DefaultWorkspacePromotionTest tests.unit.test_setup_i18n tests.unit.test_i18n_coverage -v` (35 OK); selected browser cases `FinishProjectOptionUITest` (4 OK) and `AP22HomeTest` (3 OK); `node --check` for `nova-setup.js`/`nova-home.js`; `ruff check/format` for `vibe_services.py`; `bash scripts/verify.sh quick` exit 0.
- No unrelated changes or secrets observed in the inspected files.

Verdict: PASS
