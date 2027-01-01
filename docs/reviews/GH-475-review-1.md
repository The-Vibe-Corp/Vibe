# GH-475 independent review — round 1

## Scope and evidence

Reviewed the complete change set against starting commit `c669dcb` on `feature/korbat/gh-475`: modifications to `bin/web/nova-chat.js`, `tests/browser/test_chat_ui.py`, the living support-chat documentation, feature index and import manifest, plus untracked `docs/features/GH-475.md`. `TICKET-GH-475.json` remains runner runtime state and was excluded. I also inspected the relevant chat API/job code, `SPEC.md`, and existing completion/cancellation coverage. `git diff --check c669dcb` was clean. No files were modified and no tests were run.

The following results are **supplied by the coordinator, not reproduced**: three new browser tests failed red-first for the intended reasons; the targeted three tests then passed; all 27 chat browser tests passed; 17 i18n tests passed; `verify.sh quick`, `full`, and `package` exited 0; and `full` reported 4896 tests across 126/126 modules with no baseline override.

## Supported criteria

- **V-AP2-5 polling and late persisted text:** `chatPoll()` continues session fetches after terminal states, initially every second and subsequently every fifth tick, while the chat is open (`bin/web/nova-chat.js:794-810`). Focus and visible `visibilitychange` also fetch a bound session (`:1329-1337`). Session responses render late messages and can show the localized refresh button (`:831-854`). The supplied late-reply browser test exercises automatic rendering, German/English hints, clicking, and preserved error status.
- **V-AP2-2 timeout/error preservation:** `chatSyncRunning()` reapplies `statusError` or derives the current persisted `job.state === "error"` status on every synchronization (`:450-475`), independently of the separate background element. The supplied timeout test covers polling and reload in both languages.
- **Terminal status, localization, and click/keyboard behavior:** error and cancelled states remain explicit; the new texts exist in both dictionaries; and the refresh control is a native `button`, so keyboard activation is retained. Normal completion still calls `chatFinishAssist()`, whose existing one-time apply-button guard remains intact (`:847`, `:1005-1025`). Existing browser completion tests were included in the supplied 27-test green run.
- **Documentation:** the living documentation, feature index, feature record, and manifest work-package entry are present. The qualifications below still apply.

## Blocking findings

### Medium — Unchanged terminal polls repeatedly reset the conversation scroll position

**Locations:** `bin/web/nova-chat.js:563-576`, `:824-840`, with terminal polling at `:794-810`.

Every successful session response calls `chatRenderMessages()`, even when the session fingerprint is unchanged. That function replaces all message nodes and unconditionally assigns `scrollTop = scrollHeight`. Consequently, after any terminal job, an open chat forces the user back to the bottom every second during the 30-second phase and every five seconds indefinitely afterward. A user reading older messages cannot maintain their position; DOM replacement can also disturb selection or focus within the transcript.

**Required correction:** avoid rerendering an unchanged session fingerprint and preserve scroll/focus on unchanged polls. Define late-message scrolling separately from unchanged refreshes, and add browser coverage that keeps a non-bottom scroll position across an unchanged terminal poll.

### Medium — A pre-send terminal poll can overwrite the newly running state

**Locations:** `bin/web/nova-chat.js:706-739` and `:814-843`.

The sequence and session-ID guards only order `chatPollChat()` requests. Starting a send does not invalidate an older GET for the same session. A concrete race is:

1. A terminal-session GET is in flight.
2. The user sends a new message; the POST returns the new user message and a `running` job.
3. The older GET arrives before another poll starts. Its sequence and session ID still match, so it applies the pre-send session and terminal job.

This temporarily restores the old timeout/error, hides the newly sent message, and re-enables the composer while the backend job is running. It contradicts the claimed stale-response protection and can regress the existing send/running flow.

**Required correction:** invalidate older poll responses when a same-session mutation such as send begins, or reject snapshots older than the current job generation/mutation. Add a deterministic browser test with deferred GET/POST responses covering this ordering.

**Existing running/send-flow preservation: NOT VERIFIED** until this race is addressed.

## Optional suggestions

- **Minor — make the focus/visibility test deterministic:** `tests/browser/test_chat_ui.py:1417-1451` accepts any new request within 0.8 seconds. The regular one-second terminal poll can satisfy that assertion without the dispatched event, so the test does not reliably isolate focus or `visibilitychange`. Synchronize immediately after an observed scheduled poll or control the clock/routes so only the event can produce the asserted request.
- **Minor — correct review evidence when the report is saved:** `docs/features/GH-475.md:93-94` already claims `Verdict: PASS` and links to a not-yet-existing review, while `docs/import-manifest.json:11` anticipates that file. Update the link and verdict to the actual final review round rather than retaining a pre-asserted result.

Verdict: CHANGES REQUIRED
