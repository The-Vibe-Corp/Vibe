# Independent Review — GH-462 (worktree `vibe-GH-462-4hl33ad5`, branch `feature/korbat/gh-462`, start commit `15c2dc3`)

## Scope / change set reviewed

Complete uncommitted change set inspected via `git status --short` and full diffs of all 12 modified files, plus the untracked `docs/features/GH-462.md` (read in full). No other untracked files exist. Change set matches the supplied list exactly:

- Production: `bin/web/nova-setup.js` (+1 line), `bin/web/nova-project-verify.js` (+3 lines), `bin/web/nova-chat.js` (+28 lines).
- Tests: `tests/browser/test_setup_ui.py`, `tests/browser/test_verify_scripts_ui.py`, `tests/browser/test_chat_ui.py`, `tests/unit/test_chat.py` (additions only; no existing assertions weakened — verified in the diffs).
- Docs: `docs/features/GH-462.md` (new), `docs/features/README.md`, `docs/features/current/ui-shell.md`, `verification.md`, `support-chat.md`, `docs/import-manifest.json`.

Cross-checked supporting backend code (`src/vibe/vibe_web.py`, `src/vibe/vibe_chat.py`) that the ticket names as an affected area but which is unchanged in this package.

## Acceptance-criteria assessment

**"Was noch fehlt" separator (DE & EN) — SATISFIED.** `nova-setup.js` (renderFinishMissing, ~line 5134) inserts a static `': '` text node between the step-name span (`nvSetupStepName`) and the message span. It is language-independent and renders for both `Vibe-Agent: …` and `Vibe agent: …`. The new browser test `test_finish_missing_separates_step_label_and_message_in_de_and_en` runs both languages via `subTest`, positively asserts `label + ": " + message` and negatively asserts the old concatenation `label + message` is absent, and also checks for page errors. Supplied red-run evidence (`'Vibe-AgentNoch kein Vibe-Agent eingerichtet.Schritt öffnen'`) shows the test failed for exactly the pre-fix behavior.

**Test-suite editor save button — SATISFIED.** `nova-project-verify.js` line 187 uses `tr(isTests ? 'Testsuiten speichern' : 'Prüfbefehl speichern')`; `isTests` is `key === 'tests'` (line 149), matching the single call site that passes the row key and the pre-existing `isTests` suggestion logic, so only the `VERIFY_TESTS` row changes. New key added to both the EN map (`'Save test suites'`) and the DE identity map. The new browser test asserts the exact label in EN and DE and the docstring notes the existing GH-418 check-command-label test still guards the other editors (it was part of the supplied 2-test green run). I verified the edit-button locator attribute (`data-nv-verify-script`) matches what the test targets.

**Chat message survives reload while answer is running — SATISFIED.** Two-part fix, consistent with the code:
1. Backend (pre-existing, verified at `vibe_web.py:3619-3620`): `vibe_chat.append_message(runtime, sid, 'user', …)` runs before `start_job`, so the user message is durable server-side during the run. This matches the supplied evidence that the new API test was already green pre-implementation.
2. Frontend (new): the active session ID is stored in `sessionStorage` (`nv-chat-session`) on every place a session id is learned (`chatApplySession`, `chatApplyPost`, `chatSendText`, `chatPollChat`), cleared on `session === null` and `chatSetUnavailable`, and restored at boot by requesting `GET /api/chat?session=<id>`. The backend `_get_chat` already accepts the `session` query param and returns the session plus `job` view. On boot with saved state `open`, `chatSetState('open')` starts the 1 s timer; `chatPoll` → `chatPollChat` resumes polling the running job. Minimized/closed states restore correctly when the user later opens the chat (`chatOpen` → `chatLoad`). Side keys (`nv-chat-state`, `nv-chat-side`, `nv-chat-size`) are untouched. `sid` is passed via `encodeURIComponent` (no injection) and `load_session` guards invalid IDs (`_valid_sid`), so no traversal concern.

Evidence: new browser test `test_sent_message_survives_reload_while_the_reply_is_running` (send → wait for run start → reload → assert message present → release hold → assert reply appended to the same history) and new unit test `test_user_message_is_stored_immediately_while_the_job_is_running` (asserts the user message in both the send response and `GET /api/chat?session=` while `job.state == 'running'`, then that the assistant reply is appended after `done`). Supplied red run (`'Die gesendete Nachricht ist nach dem Reload nicht mehr im Chatverlauf: ''`).

**Unit/browser tests cover the fixes — SATISFIED.** Three new browser cases plus one new API-level unit test, all behavior-focused with pre/post-conditions documented in docstrings, per the project's test conventions. They would each have caught the corresponding original bug (demonstrated by the supplied red runs).

## Full-gate status (exit 7)

The supplied `verify.sh full` result (exit 7, 4630 tests, 9 pre-existing failing modules, reproduction on the unchanged scratch baseline) is supplied evidence I did not rerun. It is consistent with the repository's documented situation: `docs/known-issues.md` already records that the full gate can report exit 7 from known pre-existing/environmental failures and lists the `ToastLanguageTest.setUpClass` error. The evidence given (failure list, baseline reproduction, empty overlap with GH-462 files, GH-462-related modules green in the full run) is adequate under AGENTS and `docs/verification-baselines.md` rules; no baseline file was changed and no check was weakened. No demand to rerun or extend the baseline.

## Documentation, manifest, index

`docs/features/GH-462.md` is proportional, accurate against the diff (including the honest statement that the backend persistence contract already existed), documents the `sessionStorage` scope limitation, and lists verification results marked as package-worktree runs. Living docs updates (`ui-shell.md`, `verification.md`, `support-chat.md`) are correct and consistent with the implementation (including "unknown or removed session ID is dropped cleanly" and "losing chat availability clears it"). README index entry added. Import manifest: work-package entry added listing all changed files with rationale; byte counts and SHA-256 refreshed for the three changed program files (`check-import-manifest.py` OK per supplied run).

## Blockers

None.

## Minor suggestions (non-blocking, no fix required)

1. **`nova-chat.js` — `chatSetUnavailable` clears the remembered session id on any boot failure.** If the boot `GET /api/chat` fails transiently (network hiccup, brief server error, chat marked unavailable), the restored `sessionStorage` id is dropped even though the session persists server-side. Impact is limited: the conversation is recoverable via the session selector, and a fresh session is created on the next send. Suggested improvement: only clear the stored id when the payload explicitly reports unavailability or an unknown session, not on a transport error. This matches the limitation already documented in `GH-462.md`, so no doc change is required.
2. **`tests/browser/test_chat_ui.py` — fake opencode hold has a hard 25 s deadline.** If a slow environment exceeded 25 s before the reload, the fake would answer before the reload and the browser test would still pass (the persisted-message assertion holds either way), slightly reducing its discriminating power in that edge. The running-state persistence is independently and explicitly covered by the new unit API test, so combined coverage remains sufficient. Optional: assert the job is still `running` after the reload before releasing the hold.

## Strengths

- Minimal, focused production changes; no unrelated refactors.
- Test-first evidence with red runs that failed for exactly the pre-fix behavior, and negative assertions (old concatenated string must not appear) that prevent regression, not just presence checks.
- Realistic chat test: hold-marker fake blocks the run without real model charges, holds are cleaned in `finally`/`setUp`/`addCleanup`, and sandbox is disabled via the documented `VIBE_ASSISTANT_SANDBOX` switch so the fake runs deterministically — a reasonable fixture choice given the hold file must be visible to the fake process.
- Honest documentation of both the reused backend contract and the `sessionStorage` scope limitation.

## Limitations of this review

- Read-only review: I did not execute any tests, syntax, secret, or manifest checks; all green/red run results and the `full` gate outcome are supplied tester/coder evidence. I verified their plausibility against the diff and code (red-run strings match the pre-fix rendering; the claimed backend call order exists at `vibe_web.py:3619-3620`; the manifest hash entries cover exactly the three changed program files).
- I could not independently confirm that the 9 full-gate failures reproduce on the baseline (no test execution); the supplied baseline-reproduction claim is taken as stated and is consistent with `docs/known-issues.md`.

All four acceptance criteria are supported by implementation and verification evidence; no Critical, High, or Medium finding remains.

Verdict: PASS
