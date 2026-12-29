Review Report — GH-455 (branch feature/m0p/gh-455, start 28e6d81)

Scope and method
- I read the ticket `TICKET-GH-455.json`, the complete changed files in the worktree, and the corresponding pre-change files in `vibe-GH-455-sb3bzqov-baseline` for comparison. This includes the new untracked file `docs/features/GH-455.md`.
- I did not edit files, run tests, or save this report.
- Supplied check output (not re-run by me): `verify.sh quick` OK (exit 0), `verify.sh package` OK (exit 0), focused unit run 36 tests OK, browser `FinishProjectOptionUITest` 11 tests OK. My conclusions below are based on reading the complete diff-relevant code, tests, and docs, not on executing those commands.

Finding counts by severity
- Critical: 0
- Major: 0
- Minor: 2
- Optional: 1

Required fixes (blocking)
- None.

Acceptance criteria
1) Reload of `#/setup` at Finish after project creation does not lose access to the incomplete project guide — PASS
   - Server persistence: `src/vibe/vibe_setup.py:48` (`PROJECT_GUIDE_STATES`), `:135-150` (`_valid_project_guide`), `:216-228` (load), `:231-244` (payload includes `project_guide`, schema stays 2 at `:50`), `:671` (`state()` returns `project_guide`), `:720`, `:727-735` (full reset clears, step reset preserves), `:753-759`, `:874-907` (`set_project_guide` validation/conflict).
   - API: `src/vibe/vibe_web.py:2255-2258` (`GET /api/setup` uses `vibe_setup.state()`), `:2712-2722` (`POST /api/setup` action `project_guide`, 400/409 mapping and 200 full state response).
   - Frontend record and restore: `bin/web/nova-setup.js:4532-4539` posts `{action:'project_guide', name, state:'open'}` after successful `/api/new`; `:4251-4273` restore guard (once, only when state `open` and project exists); `:4275-4298` reloads via `GET /api/guide?name=`; `:4906-4907` invoked from `renderFinishPanel()`.
   - Evidence in code/tests: `tests/unit/test_setup.py:683-841` (round trip, old file, invalid values, preservation, reset, checksum conflict), `:1053-1179` (API); `tests/unit/test_project_guide.py:1008-1072` (save marker behavior); `tests/browser/test_setup_on4_ui.py:1327-1396` (create -> reload -> guide visible with eight fields and GET by name).

2) After saving or skipping the guide, the step cleanly moves to the completed state — PASS
   - Saving: `src/vibe/vibe_web.py:4111-4125` best-effort marks matching `open` marker `saved` only after successful `vibe_guide.apply`, wrapped in `try/except`; failures/conflicts/unrelated projects leave setup unchanged. Frontend closes guide and syncs: `bin/web/nova-setup.js:4331-4338`.
   - Skipping: `bin/web/nova-setup.js:4345-4379` posts `state:'skipped'` via `POST /api/setup`, does not call `/api/guide`, clears `projectGuide`, syncs; saved/skipped markers are not restored because `maybeRestoreProjectGuide()` requires `state === 'open'` (`:4266`).
   - Evidence in tests: `tests/unit/test_project_guide.py:1008-1072` (save marks saved; unrelated/failed save untouched); `tests/unit/test_setup.py:1081-1096`; `tests/browser/test_setup_on4_ui.py:1363-1396` (skip marker, no `/api/guide` POST, no `SPEC.md`), `:1398-1447` (saved stays closed after reload).

3) Browser test simulates project creation -> page reload -> guide still visible/reachable — PASS
   - `tests/browser/test_setup_on4_ui.py:1327-1396` uses `create_project_via_ui` (real UI form, `:835-852`), `reload_and_open_finish()` (`:1076-1083`), asserts guide visible with eight fields (`:1034-1051`), asserts `GET /api/guide?name=<name>` occurred (`:1354-1358`), and asserts skip marker/traffic/`SPEC.md`.
   - Companion saved-path reload test: `tests/browser/test_setup_on4_ui.py:1398-1447`.

Contract spot-check (verified by reading)
- Schema stays 2; old files without field load as `null` without conflict; invalid stored values load as `null`; checksum conflict respected — confirmed in `src/vibe/vibe_setup.py:50`, `:135-150`, `:205-228`, and tests `tests/unit/test_setup.py:719-790`, `:830-841`.
- Existing writes preserve marker; full reset clears; step reset preserves — confirmed in `src/vibe/vibe_setup.py:720`, `:727-759`, `:787-807`, `:910-953`; test `:792-828`.
- `POST /api/setup` action `project_guide`: 200 with full state, invalid -> 400, conflict -> 409 — `src/vibe/vibe_web.py:2712-2722`; tests `tests/unit/test_setup.py:1059-1159`.
- Existing tests adjusted only where required: `NoSecretsTest` key set and `GET /api/setup` shape include the new key (`tests/unit/test_setup.py:619`, `:962-964`); browser language loop now skips the open guide to avoid server-side restore between languages (`tests/browser/test_setup_on4_ui.py:1236-1243`); new unit API tests clear `setup.json` in `setUp` for isolation (`tests/unit/test_project_guide.py:888-891`). No weakened assertions found.

Minor findings (non-blocking)
1. `docs/handbuch.md:132` still says `setup.json` contains only step states, timestamps, and the detected OpenCode version. It now also contains transition-card states (pre-existing) and, with GH-455, the `project_guide` marker. Consequence: user documentation contradicts the actual file contents described accurately in `docs/features/current/ui-shell.md:202-209`. Recommendation: update that sentence to mention card states and the optional project guide.
2. `bin/web/nova-setup.js:4540-4542`: failures of the `POST /api/setup` `project_guide: open` call after project creation are silently swallowed. Consequence: in a conflict or transient server failure, the project is created and the guide is shown locally, but it will not be restored after reload and the user gets no indication. Recommendation: at least surface a non-blocking status/error or retry once, given the open-marker write is the persistence step for acceptance criterion 1.

Optional suggestions
1. `bin/web/nova-setup.js:4262-4273` / `:4287`: when restoring an open guide for project `name`, `selectedProject` is not set to `name`. With an older project present that sorts first, `ensureSelectedProject()` (`:3620-3627`) may select a different project; after skipping/saving the restored guide, the package form can default to that older project instead of the restored one. Recommendation: assign `selectedProject = name` when the restore succeeds (consistent with the creation flow at `:4548`). Also, `projectGuideRestoreKey` is set before the GET completes, so a single transient failure (`:4288-4293`) prevents retry on later renders/visibility refresh; this matches the documented "never retries in a loop" choice, so it is optional.

Verdict: PASS
