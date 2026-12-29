## Review Report — GH-460 (round 1)

**Change set reviewed:** all uncommitted changes in `/var/log/custom/vibe-dev/worktrees/vibe-GH-460-yv88v8t6` on top of starting commit `4ea1f97` (branch `feature/korbat/gh-460`), confirmed via `git status --short` and full `git diff`: 18 `bin/web/*.js` files, 3 docs files + manifest, new `docs/features/GH-460.md`, 6 test files. Matches the declared scope; nothing untracked beyond `docs/features/GH-460.md`. **Note on method:** maximum review steps were reached before final verification commands could run; findings below are based on the completed static inspection plus the supplied check output.

### Evidence gaps

- I did not rerun any tests (read-only reviewer); all test results below are **supplied** check output. The baseline reproduction of the 9 failing `full`-gate modules and of `ReviewActivityParityTest` was likewise not re-executed; supporting static evidence exists (baseline copy present, `ToastLanguageTest`/`ReviewActivityParityTest` untouched by this diff, asserted behavior of failing tests not weakened).

### Satisfied criteria (grouped)

1. **Routine confirmations no longer enter the bell** — `toast()` in `bin/web/nova-core-base.js:258–278` persists only when `opts.persist === true` (with `store:false` veto retained); `NV.notify` (`:282–284`) is the sole opt-in (`persist:true, store:true`); no caller passes `store:false`. Verified transient: `Antwort gespeichert` (`nova-widgets.js:566`, `nova-project-status.js:257`), `Sprache gespeichert` (`nova-settings-base.js:699`), `Prüfbefehl gespeichert` (`nova-project-verify.js:214`), `Prüfung gestartet` (`nova-project.js:106` via `nvpPost` success path, `nova-project-core.js:452`). Browser evidence: new tests in `test_shell_ui.py`, `test_settings_ui.py`, `test_verify_scripts_ui.py`, `test_verify_result_ui.py`, `test_activity_ui.py` (supplied: 8+3+4+2+2 OK).
2. **Errors/warnings/action-required still reliable in bell** — all failure paths (`ok === false` results, caught exceptions, shared inline-error helpers) across the 18 converted files now call `NV.notify` with `kind:'error'/'warning'`; question notifications keep `kind:'question'`. I scanned every remaining `toast(` callsite (75 matches): all are success confirmations or pre-existing inline-only paths (e.g. `nova-evals.js` `nvEvalError` shows inline only, no toast, unchanged from before this package). No routine confirmation was made persistent and no error path found still using plain `toast()`.
3. **Browser test verifies save toasts stay out of the bell** — three dedicated tests (language save, verify-command save, verification-started storage check) assert empty `localStorage['nv-notifications']`, unchanged counter, and empty panel.
4. **Two channels + prioritized bell** — `bellPriority()`/`renderBell()` (`nova-core-shell.js:565–698`) sort merged stored+live rows: error/failed/blocked → question → warning → passed verification → info/running; stored `kind` values are never rewritten (test asserts this). Verify rows have stable keys (project+state+mode+timestamps), output link, dismiss button. Legacy stored entries without `kind` default to `info` → lowest priority; dismiss/clear behavior covers new rows. Tests supplied: 8 shell, 4 verify-result, 2 stored-bell/failure-run OK.
5. **Docs/manifest** — `docs/handbuch.md`, `docs/features/current/ui-shell.md`, `README.md`, new `GH-460.md` with per-criteria verification table including explicit limitations; `docs/import-manifest.json` has the GH-460 entry and refreshed sizes/hashes (`check-import-manifest.py` OK, 142 files, supplied).

### Blockers

None.

### Minor (suggestions, non-blocking)

- **Pulse cost of verify rows** — `NV.pulse()` (`nova-core-shell.js:488–510`) calls `GET /api/verify?name=` for **every** project on each `refreshBell()`; the server (`vibe_services.py:849–892`) reads up to 200 KB of verify log per completed-verify project per call, and `refreshBell()` also fires on every persistent notification. Fine at current scale; a lighter state-only endpoint or restricting to non-idle states would bound it.
- **Chained error texts lose their i18n key in storage** (`tr(...) + String(...)` — documented in `GH-460.md` Limitations); acceptable, noted for a future pass.
- `NV.notify` would override a caller's `store:false` (no current caller uses it); harmless today.

### Supplied results not re-verified

Focused browser suites, unit module (40 OK + pre-existing `ToastLanguageTest.setUpClass` error), `check-syntax.py`, `verify.sh quick` (green), `verify.sh full` (exit 7, 9 modules — all claimed reproduced identically on the unchanged baseline; the failing tests' assertions are untouched by this diff, so the failures are credibly pre-existing and not caused by GH-460). The pre-existing `ReviewActivityParityTest` failure (3 vs 2) is equally reproduced on baseline and its assertions were not weakened (comments only).

Verdict: PASS
