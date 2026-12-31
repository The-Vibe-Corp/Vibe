## Scope

Reviewed the uncommitted GH-450 round-2 change set in `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-450-uqizuy06` (branch `feature/m0p/gh-450`, base `28e6d81`) against round-1 review `docs/reviews/GH-450-review-1.md` and ticket `TICKET-GH-450.json`. I did not edit any files and did not re-run checks.

Evidence reviewed (code/tests/docs):
- `src/vibe/vibe_web.py` (`continue_preview`, `_continue_plan`, `_continue_selected_harness`, `GET /api/sessions` entry enrichment, `GET /api/continue-preview`, `POST /api/sessions continue`, `POST /api/continue`/`start_continue` contract).
- `bin/web/nova-output.js` (main continue preview/cache/label/hint, main continue dialog/POST, session-row resume dialog/POST, resume-box row disablement).
- `bin/web/nova-project.js` (overview session-row mode/unavailable handling, i18n strings).
- `bin/web/nova-project-actions.js` (work-board ticket resume dialog path).
- `bin/web/nova-widgets.js` (`NV.resumeDialog`: fresh preview fetch, target/mode/message rendering, disabled confirm on refusal, cancel closes without POST, trimmed instruction passed only on confirm).
- Tests named in handoff: `tests/unit/test_sessions_api.py` (`ContinuePreviewTest.test_preview_without_session_approves_captured_missing_from_registry`, `SessionsResumeModeTest.test_entry_is_unavailable_when_selected_harness_cannot_resume`), `tests/browser/test_output_ui.py` (`test_main_continue_previews_without_session_parameter`, `test_resume_rows_disabled_when_resume_not_supported_by_harness`), `tests/browser/test_project_ui.py` (`test_resume_buttons_disabled_when_resume_not_supported_by_harness`).
- Docs: `docs/features/GH-450.md`, `docs/features/current/runs-output.md`, `docs/features/current/ui-shell.md`, `docs/baseline.md` (spot-checked relevant sections), `docs/reviews/GH-450-review-1.md`.

Reported checks (not re-run by me): focused unit modules 261 OK; focused browser classes 23 OK; `test_i18n_coverage`/`test_baseline_inventory`/`test_documentation_contract` 31 OK; `bash scripts/verify.sh quick` exit 0 green.

## Round-1 finding 1 (blocker) — resolved

The output main "Fortsetzen" control now matches `POST /api/continue` captured-session semantics:
- `requestContinuePreview()` fetches `GET /api/continue-preview?name=...` with no `session` parameter (`nova-output.js`), so the preview uses the same captured-session/no-registry-required path as `start_continue()`/`POST /api/continue`.
- The main control opens `NV.resumeDialog({name, onConfirm})` with no `session`; confirm posts only `{name, instruction?}` to `/api/continue` (no session field).
- Session-row resume keeps session-specific behavior: dialog is opened with `{name, session}` and confirm posts to `/api/sessions` with `action: "continue"` and that session.
- Refused/no-start preview is surfaced on the main control: when preview is not ok, tooltip/hint show the preview refusal message (neutral fallback when absent); when there is no session the button is disabled.

Backend contract is consistent: `continue_preview(name, session=None)` without session reads the captured state-file session, tolerates a missing registry entry (uses it only for recorded package context), checks harness continue support the same way as `start_continue()`, and selects target package with the temp-state-path selector. With a session it keeps registry-membership + `session_resume_supported()` validation, matching `POST /api/sessions`.
The named regression test `test_preview_without_session_approves_captured_missing_from_registry` covers the exact asymmetry (no-session preview approves captured-but-unregistered session; session-specific preview refuses with Register message; actual `POST /api/continue` accepts). The browser test `test_main_continue_previews_without_session_parameter` asserts no `session` query on label/dialog preview requests and confirms POST `/api/continue` carries name + trimmed instruction but no session.

## Round-1 finding 2 (medium) — resolved

Harness resume support is now reflected in session-list data and UI:
- `GET /api/sessions` computes `resume_supported = session_resume_supported()` once and selects harness via `_continue_selected_harness()` only when supported. Unsupported => every entry gets `resume_mode: "unavailable"` and `target_package: None`. Supported => mode/target are computed via `_continue_plan(..., selected_harness, ...)` (not hardcoded `opencode`).
- Overview session rows (`nova-project.js`) treat `resume_mode === "unavailable"` or top-level `resume_supported === false` as unavailable: disabled "Fortsetzen" button with harness-limitation tooltip; `none` remains disabled with "no open package" tooltip; resume/new keep mode-specific labels/tooltips.
- Output session rows (`nova-output.js`) apply the same unavailable/none disablement and explanatory tooltips; resume/new labels remain mode-aware.
- Main continue control shows preview refusal message in tooltip/hint (covers the no-session Pi/refusal case through the preview response).
- i18n entries for the harness-unavailable/refusal strings are present in the touched UI modules; docs updated (`runs-output.md`, `ui-shell.md`, `GH-450.md`, `baseline.md`) to describe unavailable mode and selected-harness selection.

Named tests cover the data and UI: `test_entry_is_unavailable_when_selected_harness_cannot_resume` asserts `resume_supported` false and entries carry `unavailable`/`null` target under Pi; `test_resume_buttons_disabled_when_resume_not_supported_by_harness` (project) and `test_resume_rows_disabled_when_resume_not_supported_by_harness` (output) assert disabled "Fortsetzen" with harness-explanation tooltip for both unavailable-marked and otherwise-resumable rows when `resume_supported` is false.

## Original GH-450 acceptance criteria (regression check)

- No immediate start without confirmation: resume actions open `NV.resumeDialog` before POSTing (overview session row, output session row, output main continue, work-board ticket resume). `NV.resumeDialog` fetches a fresh preview and only invokes `onConfirm` on explicit confirm click.
- Dialog shows exact target package ID/title and mode, allows cancel without side effects: dialog renders target (`nv-resume-target`), mode (`nv-resume-mode`) including existing/new-session/no-start, refusal message; Cancel closes context only; confirm is disabled when preview is not ok / mode none.
- Label/tooltip match technical behavior (same session vs next package): mode-aware labels/tooltips present for overview/output rows; main continue uses preview mode for label/title/hint and refusal message when refused.
- Optional follow-up instruction: textarea present; confirm trims and passes text; callers omit empty instruction; `/api/sessions continue` and `/api/continue` validate instruction (`validate_instruction`).
- Browser coverage present for cancel/confirm across overview/output/work-board surfaces (existing GH-450 browser cases referenced by feature doc and the focused classes reported green).

No code path found that starts a run before dialog confirmation. Preview remains side-effect-free (temp state path in `_continue_target_package`; no session/tmp writes).

## New issues / residual risks

- Non-blocking: the output main-continue preview is cached per main session while stopped (`requestContinuePreview` returns early when `continuePreviewSession === mainSession`). If the resumable target/mode changed without a session change, the main button label/hint could be stale until the dialog is opened; the dialog itself fetches a fresh preview and remains the authoritative gate (confirm disabled on refusal). This does not allow an unconfirmed or side-effectful start, but it is a small label-staleness edge case.
- Non-blocking (observation): when a no-session preview is refused, the main continue button remains clickable and opens the dialog (which correctly disables confirm and shows the refusal). That is safe but slightly less direct than disabling the button; the hint/tooltip do carry the refusal.

No new blocker or behavior regression introduced by the fixes was found.

Verdict: PASS
