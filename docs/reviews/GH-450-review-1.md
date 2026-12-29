## Verdict

The change set implements the core GH-450 UX: resume actions now open a confirmation dialog before POSTing, the dialog shows target package/mode/refusal and supports an optional instruction, and the added tests cover cancel/confirm across overview, output, and work-board surfaces. I did not find evidence of a side-effectful preview path or shell-injection issue in the instruction transport. However, the output-view main “Continue” control previews the wrong resume path, which can falsely block a resume that the existing `/api/continue` endpoint would still accept.

## Evidence reviewed

- Ticket/docs: `TICKET-GH-450.json`, `docs/features/GH-450.md`, `docs/features/current/runs-output.md`, `docs/features/current/ui-shell.md`.
- Code: `src/vibe/vibe_web.py`, `src/vibe/vibe_cli.py`, `src/vibe/vibe_cli_run.py`, `src/vibe/vibe_runner.py`, `bin/web/nova-widgets.js`, `bin/web/nova-project.js`, `bin/web/nova-project-actions.js`, `bin/web/nova-output.js`.
- Tests (spot-checked): `tests/unit/test_sessions_api.py` (`ContinuePreviewTest`, session resume-mode/instruction cases), browser resume-dialog cases in `tests/browser/test_project_ui.py`, `tests/browser/test_output_ui.py`, `tests/browser/test_work_ui.py`.
- Reported checks (not re-run by me): `bash scripts/verify.sh quick` green, `bash scripts/verify.sh package` green, 290 affected unit tests green.

## Findings

### 1. Blocker — output “Continue” preview uses session-specific validation but the action uses captured-session continue

- `bin/web/nova-output.js:462-465` loads the continue preview with `session=mainSession` when present.
- `bin/web/nova-output.js:851-868` opens the same session-specific preview (`NV.resumeDialog({session: mainSession})`) but confirms by POSTing only `{name, instruction}` to `/api/continue`.
- `/api/continue` still continues the captured session via `start_continue()` (`src/vibe/vibe_web.py:905-945`, handler at `3845-3866`), which reads the session from the project state file and does not require a registry entry.
- The session-specific preview path rejects when the named session is not in the project registry (`src/vibe/vibe_web.py:1114-1121`).

Impact: a captured session that is resumable by `/api/continue` but missing/mismatched in `sessions.json` is shown as refused in the dialog and cannot be confirmed from the main output Continue button. This is a regression relative to the previous direct continue action and means the preview is not validating the same operation it triggers.

Suggested direction: for the main output continue control, use the no-session preview path (matching `/api/continue` semantics), or change the action to the session-specific `/api/sessions continue` path consistently. Add a regression test for “captured session present, registry entry missing”.

### 2. Medium — session-list mode labels ignore Pi/non-resumable harness state

- `GET /api/sessions` computes `resume_mode`/`target_package` with `_continue_plan(..., "opencode", ...)` and never applies `session_resume_supported()`/harness refusal (`src/vibe/vibe_web.py:2213-2228`).
- The overview/output session-row buttons render enabled “Sitzung fortsetzen” / “Nächstes Paket starten” labels from `resume_mode` alone (`bin/web/nova-project.js:434-466`, `bin/web/nova-output.js:751-785`); `resume_supported` from the API response is not used.

Impact: on Pi (or an unreadable/conservative resume-unsupported selection), pre-click labels/tooltips can claim a resume/next-package start is possible even though the technical behavior is refusal. The dialog preview does block confirmation, so there is no accidental run, but AC3 (“label and tooltip exactly match actual technical behavior”) is not fully met for this case.

Suggested direction: factor resume support into the emitted mode/label data (or disable/label rows as non-resumable when `resume_supported` is false) and cover with a unit/browser case.

## Non-blocking notes

- Preview side-effect safety looks good: `continue_preview` selects packages via `_continue_target_package()` using `tempfile.TemporaryDirectory` as `state_path` (`src/vibe/vibe_web.py:1032-1060`), and `ContinuePreviewTest` asserts no session/tmp side effects.
- Instruction transport is bounded and shell-safe: web/CLI validate trimmed max-4000-char text (`vibe_cli_run.py:66-82`, `vibe_web.py:3670-3674`, `3860-3864`); CLI exports base64 `VIBE_INSTRUCTION_B64` (`vibe_cli_run.py:112-115`); runner decodes with size/UTF-8/base64 guards and appends once on first prepared package (`vibe_runner.py:3268-3286`, `4005-4033`, `4778-4781`).
- The `vibe_runner.py` refactors called out (`_abort_missing_install`, `_verify_outcome`) are behavior-preserving based on call-site/field mapping (`3445-3470`, `4173-4228`).
- Dialog rendering uses DOM text nodes (`el`/`textContent` paths), not `innerHTML`, for target/mode/message content (`bin/web/nova-widgets.js:768-834`).

Verdict: CHANGES REQUIRED
