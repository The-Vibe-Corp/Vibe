# Independent Review Report — Work Package GH-415

**Scope:** GH-415 (PO finding 8: "Entwicklungsordner: Ablehnung und 0 Projekte sind verwirrend"), branch `feature/m0p/gh-415`, change set `28e6d81..7af25cf`, 18 files per the GH-415 entry in `docs/import-manifest.json` (5 program files, 8 docs, 5 test files). Read-only review; no files changed.

## How I checked

- No shell/git tool is available to this review session, so I could not execute `git diff`/`git show` or rerun the test/verify commands. I reconstructed the change set from the manifest's GH-415 file list and compared each listed file against the package start state in `vibe-GH-415-93wz07ad-baseline/` (same files without `.git`/`.vibe`), reading surrounding code in both trees.
- I audited every per-root project-attribution site with `grep` over `src/` (`dirname(` attribution, `roots()`, `project_map`, `projects()`), and audited the i18n tables in `bin/web/nova-setup.js` against the actual German/English dictionaries.
- I could not independently verify the manifest hashes/byte counts (no code execution); the recorded `python3 scripts/check-import-manifest.py` result is the evidence for those.

## Findings

### 1. Minor (non-blocking): outdated test counts in the GH-415 delivery record
`docs/features/GH-415.md:92` records "16 tests OK" for `DiscoveryTest` + `RootsTest`, and `docs/features/GH-415.md:96` records "158 tests OK" for the three unit modules. The committed tree contains 18 tests in those two classes (`tests/unit/test_project_management.py`: 13 in `DiscoveryTest`, lines 110-310; 5 in `RootsTest`, lines 343-456) and 160 test methods across the three modules (98 + 40 + 22), matching the final observed evidence "160 OK". The two numbers predate the last two added tests. Documentation accuracy only; no behavior or contract impact. Recommend refreshing the table.

### 2. Informational: residual UI-language behavior (accepted by decision 6)
The PO's "English in a German UI" observation is mitigated, not eliminated: the German text now exists as the German dictionary identity (`bin/web/nova-setup.js:5717`), but users who never chose a language still get English because of the language default (`bin/web/i18n-core.js:27`, `src/vibe/vibe_ui_config.py:41`). This is documented with evidence in `docs/known-issues.md:358-383` and deliberately left out of scope. The German text renders correctly once German is selected; I consider this acceptable given the decisions, but it is a residual limitation of the ticket's first observation.

### 3. Informational: no browser assertion for the repository-root project count
The "0 projects" surface is covered at unit/API level (`/api/roots` row, `_post_roots` message, `vibe roots` output, setup probe), and browser tests cover the new error/explanation texts. There is no browser test asserting that a repository root row shows "1 Projekt"; the API test `test_adding_a_root_that_is_itself_a_repository_lists_it` covers the data the UI renders. Optional improvement, not a gap in contract coverage.

## Root-itself rule: consistency audit (no missed site)

- `src/vibe/vibe_projects.py:198-225` (`project_map`): the root itself is added when `_is_project_dir(root)` (`.git` dir/file or `.vibe`, helper at 149-157), keyed by `os.path.realpath(root)` and ranked/deduplicated exactly like child candidates at 211-214. A repository root still lists its children.
- `src/vibe/vibe_services.py:453-475` (`roots_info`, `GET /api/roots`): realpath clause at line 471.
- `src/vibe/vibe_web.py:2922-2961` (`_post_roots`, success message): realpath clause at line 2945.
- `src/vibe/vibe_cli.py:160-188` (`cmd_roots`, also `vibe scan` via dispatch at 3154): realpath clause at line 179.
- `src/vibe/vibe_setup.py:432-448` (`_project_probe`): counts `vibe_projects.projects()`, so it inherits the rule without a separate site.

A repo-wide search for `dirname(v)`/`dirname(value)` attribution found exactly these three per-root sites; none was missed. The `Nicht für vibe vorbereitet` hint remains the uniform `is_init()` rule (CLI line 182), as decided and documented.

## i18n contract

- Both tables share the same German source key: `bin/web/nova-setup.js:233` (`NV_WORKSPACE_ERRORS`) and `:251` (`NV_FS_ERRORS`), with `{{path}}` and `{{example}}`.
- English translation at `:5285`; German identity at `:5717`. Placeholders in the English text are exactly `{{path}}` and `{{example}}`; German renders as the source itself, English is actually translated.
- The dev-folder explanation at `:3994` keeps the GH-292 opening sentence and appends the rule (folder contains project folders as subfolders; a folder that is itself a repository counts as a project); English at `:5266`, German identity at `:5698`.
- `nvSetupErrorMessage()` (`:642-651`) injects `example` from `nvSetupExamplePath()` (`:654-660`) for every coded error, so every `path_too_broad` call site (workspace and `/api/fs`) renders the example. No call site was left bypassing it.

## Server side

`_too_broad_error()` (`src/vibe/vibe_projects.py:79-88`) is shared by `root_add()` (line 597) and `make_dir()` (line 720), keeps the stable code `path_too_broad`, states the rule and gives an example. `_root_too_broad()` is unchanged, so the home-directory/system-folder rejection behavior is unchanged; only the message improved. The documented difference between the fixed Linux server example and the OS-specific UI example is accurate and recorded in `docs/features/GH-415.md:79-83,110-111`.

## Test-evidence assessment

- No test was deleted or weakened. Comparing method names against the baseline: `test_project_management.py` 88→98, `test_onboarding_api.py` 36→40, `test_setup_i18n.py` 20→22, `test_ui_language_consistency.py` 31→32, `test_setup_on4_ui.py` 31→31 (two existing browser tests extended). Every baseline method still exists; modified tests (browser explanation, browser too-broad, mkdir stable codes) keep their old assertions and add new ones.
- The new tests are behavior-oriented and meaningful: root-itself for `.git` dir, `.git` file and `.vibe`; children still listed; plain parent not counted; parent/child dedupe; `roots_info`; setup probe; CLI count plus uniform unprepared hint; API add/scan/remove; DE/EN rendering for both error tables and the explanation; browser DE/EN rendering.
- I could not verify the red-before-green history statically; by reasoning the new tests would fail on the baseline (no root-itself branch, old messages lacking rule/example, no German key). The orchestrator recorded actual red runs.
- Recorded final results (orchestrator-supplied): `bash scripts/verify.sh quick` exit 0, 160 OK for the three unit modules, 32 OK for language consistency, 4 OK for the browser workspace class, manifest and syntax checks OK. I could not rerun them in this session.

## Documentation

`docs/handbuch.md:191`, `docs/features/current/projects.md:22-52,145`, `docs/features/V-008.md:64-69`, `docs/features/GH-292.md:33-39`, `docs/features/README.md:29`, `docs/known-issues.md:358-383` and `docs/features/GH-415.md` describe the implemented behavior accurately; the known-issues evidence references (`i18n-core.js:27`, `vibe_ui_config.py:41`, `nova-setup.js:5285`) are correct. Only the two stale verification counts above are inaccurate.

## Ticket expectations

1. Error with rule and example: met on server and in the setup UI, in German and English, for both `/api/roots` and `/api/fs`, with the stable code unchanged.
2. Chosen folder that is itself a Git repository: met. It is discovered as a project named by its basename, deduplicated by realpath, counted consistently in web UI, API message, CLI and the setup probe, and the explanation tells the user that such a folder counts as a project.

## Conclusion

The implementation is correct, complete against the ticket, consistent across all counting sites, and the i18n contract is satisfied. The only concrete defect is a stale pair of test counts in the delivery record (minor, non-blocking); the language-default residual is documented and deliberately out of scope.

Verdict: PASS
