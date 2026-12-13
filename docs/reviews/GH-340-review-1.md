## Review Report — GH-340 (round 1)

**Scope inspected:** Full uncommitted change set against starting commit `e91f826` in `/var/log/custom/vibe/worktrees/vibe-GH-340-gndku3vd` (branch `feature/korbat/gh-340`): `bin/web/nova-setup.js`, `bin/web/nova.css`, six browser test files, `tests/unit/test_output_view_api.py`, and all docs including untracked `docs/features/GH-340.md`. No server-side files changed, which matches the coordinator decision that `POST /api/setup` keeps `skip`/`reset` for scripts. All check results cited below are supplied by the tester/coder; I did not re-run them, but I read the tests themselves to confirm they prove the contract.

### Criteria evidence

**1. Remove *Überspringen*, *Zurücksetzen*, *Run starten*, run explanation/error area — no replacement**
- `nova-setup.js`: `setupFooter()`, the `runArea`/`runRow`/`run`/`runHint`/`runNote`/`runError` nodes, `startRun()`, `updateRun()`, `openCodeReady()`, `drawRunError()`/`showRunError()`/`clearRunError()`, and the `act()` function are all removed; grep confirms no dangling references (`act(`, `updateRun`, `setupFooter`, `pendingSync`, `data-nv-setup-run*`, `data-nv-setup-skip`, `data-nv-setup-reset`). Removed CSS blocks in `nova.css` match.
- Tests genuinely prove absence: `OnboardingControlsUITest.test_setup_has_no_skip_reset_or_run_controls_in_de_and_en` walks **all five steps in DE and EN at 390 px**, asserting zero count for all six removed selectors *and* that the removed visible button labels ("Run starten"/"Überspringen"/"Zurücksetzen" and EN equivalents) appear nowhere — a stronger check than selector-only counting. `RunStartLocationUITest` verifies the assistant has no run control while the project view keeps `[data-nv-run-start]` (with a project that has verification set up).
- The renamed `test_opencode_version_is_detected_without_access` keeps the OpenCode-detection assertions and swaps only the deleted run-button assertions for `assert_no_setup_run_controls()` — exercised at states D, E, and F, so coverage of remaining behavior is not weakened. The skip-button tests (`test_skipped_step_is_visible_and_survives_reload`, language-switch test) now skip via the API, which matches the new API-only contract, and still assert the skipped state renders and survives reload. Tests for the deleted run-error/run-start UI paths were removed along with that code — correct, not weakening.

**2. Finish step: one *Demo ansehen*/*View demo* button with bilingual explanation, auto-starting the tour**
- `renderFinishDemo()` adds exactly one `[data-nv-demo-open]` button plus a visible explanation paragraph inside the finish panel; `openDemoTour()` calls `NV.demo.open()` and, only when the promise resolves with `result.ok !== false`, calls `NV.demo.start()`, which (`nvDemoTourStart`) resets to station 1. Error paths (toast + `null` resolution) do not start the tour.
- `test_finish_step_shows_the_demo_button_with_a_bilingual_explanation` asserts exactly one enabled button on `finish`, correct per-language label ("Demo ansehen"/"View demo"), a ≥30-char visible explanation mentioning the demo, differing DE/EN texts, and zero demo buttons on the other four steps. `test_finish_demo_button_opens_demo_and_starts_the_tour` proves the full contract end-to-end: one click creates the demo project (checks `demo.json` marker with DE language), the tour is visible at station 1 without a second press, closes cleanly, and the demo's read-only banner/locked run button survive. The old EN test was strengthened (now asserts exactly one button with the "View demo" label on `finish` instead of `>= 1` anywhere in `#/setup`).
- Read-only behavior of the demo is re-asserted inside the new test (banner visible, run button disabled with the AGENT_MESSAGE explanation) and the pre-existing demo tests remain.

**3. Finish tutorials, project form, package form, project guide unchanged**
- No diff touches the four tutorial definitions, the project/package form logic, or the guide ("Ohne Leitfaden weiter" at line 3135 is the guide's own button, untouched). The only dictionary changes are the new demo explanation strings and the `Station`→`Stop` EN fix.

**4. Localized defect fix (duplicate EN tour-progress translation)**
- `nova-setup.js` EN now maps `'Station {{n}} von {{total}}'` → `'Stop {{n}} of {{total}}'`, identical to `nova-demo.js` (line 582), so whichever module loads last no longer overrides the demo's translation. The existing demo EN test already asserts "Stop 6 of 6"; no test asserted the old "Station" EN value, so nothing was weakened. Documented in `docs/features/GH-340.md` and `docs/import-manifest.json`. Acceptable as a small, correctly-scoped localized fix.

**5. Flake fix in `tests/unit/test_output_view_api.py`**
- The pagination case now computes `now_ms = (int(time.time()) + 5) * 1000` **after** the comment explaining the root cause (run-register `started` is second-precise; the child fell out of the run filter at a second boundary). The +5s pattern matches the pre-existing `write_state` fixture (`started: now + 5`, line 2951), and pagination itself is still genuinely exercised (150 sessions, target on page 2, assertions require ≥2 session requests and a `cursor=` request). Supplied evidence: 12/12 fresh processes + 10/10 module runs green, negative probes (pagination disabled, child before run start) still fail as intended. `docs/known-issues.md` correctly marks this case resolved and leaves only the ENOTEMPTY `test_pause_after_package` flake open — consistent with the supplied narrative.

**6. Docs accuracy**
- `docs/handbuch.md`, `docs/features/current/ui-shell.md`, `docs/features/GH-340.md`, and `docs/features/README.md` all state: no skip/reset/run controls in the assistant, skip/reset still available via `POST /api/setup`, runs start only in the project view, demo button only in the finish step with auto tour start. The obsolete "Skipping is available for every step" sentence was removed from `ui-shell.md`. The `import-manifest.json` byte/SHA-256 updates for `nova-setup.js` and `nova.css` are validated by `tests/unit/test_import_manifest.py::test_repository_matches_committed_manifest`, which ran green in the supplied full run (3987 tests, exit 0).

### Minor suggestions (optional, non-blocking)

1. **Unused translation keys** — `bin/web/nova-setup.js` lines 3850–3852 (EN) and 4185–4187 (DE) still carry `'Überspringen'`, `'Zurücksetzen'`, and `'Run starten'` dictionary entries whose only consumers were the removed buttons. Harmless dead keys; a later cleanup could drop them.

### Material evidence gaps

None. All criteria are supported by inspected tests plus supplied green results (`verify.sh full` exit 0, 3987 tests, 122/122 modules; quick rerun green after the documentation-only edits; no baseline entries added or weakened).

Verdict: PASS
