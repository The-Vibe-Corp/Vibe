# GH-475 independent review — round 2

## Scope and evidence

Reviewed the complete current change set against `c669dcb`, including the untracked feature record and `docs/reviews/GH-475-review-1.md`. The coordinator will add review 2 after receiving this report. `TICKET-GH-475.json` remains excluded runtime state. `git diff --check c669dcb` is clean. I made no changes and ran no tests.

Supplied, not reproduced: both new regression tests failed red-first on the reported defects and then passed; all 29 chat browser tests passed; 17 i18n tests passed; and final-state `quick`, `package`, and `full` exited 0, with `full` reporting 4896 tests, 126/126 modules, and no failures.

## Round-1 follow-up

- **Unchanged-poll scroll/DOM blocker: resolved.** `chatPollChat()` now computes the incoming fingerprint and calls `chatRenderMessages()` only for a changed/missing fingerprint, a session change, or explicit refresh (`bin/web/nova-chat.js:846-865`). Unchanged responses update session/job/status without replacing message nodes or touching `scrollTop`. `test_unchanged_terminal_poll_keeps_scroll_and_message_nodes` checks a non-bottom position and preservation of a marked message node (`tests/browser/test_chat_ui.py:1255-1355`).
- **Pre-send stale-response blocker: resolved.** `chatInvalidatePolls()` advances the applied sequence and clears the in-flight marker (`bin/web/nova-chat.js:821-826`). Send start/success, cancel, new/select session, and successful post application invoke it; older responses fail the sequence check at `:842`. The deferred-response regression holds a genuine pre-send terminal snapshot, completes a new running send, then releases the old response and verifies that the sent message, running status, and disabled composer remain intact (`tests/browser/test_chat_ui.py:1588-1723`). The previous running/send-flow **NOT VERIFIED** designation is therefore cleared.
- **Focus/visibility test suggestion: resolved.** The test now synchronizes after an observed scheduled poll and uses a shorter event window (`tests/browser/test_chat_ui.py:1516-1531`, `:1556-1574`).
- **Review-documentation suggestion: resolved.** The feature record records round 1 and links round 2 without pre-asserting its verdict; the manifest includes both review records and the refreshed program hash.

No new Critical, High, or Medium regression was found in the complete change set. The V-AP2-5/V-AP2-2 behavior and existing completion paths remain supported by the inspected implementation and supplied green suites.

## Optional suggestion

- **Minor — wait for completed responses in the scroll regression:** `tests/browser/test_chat_ui.py:1326-1333` counts request events and immediately inspects the DOM. On a slow run, those responses might not yet have been applied, allowing a false green. Tracking two completed `/api/chat` responses would make the regression deterministic. The supplied red-first result and the production-code inspection nevertheless support the current fix.

Verdict: PASS
