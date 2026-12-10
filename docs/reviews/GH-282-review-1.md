# Independent Review — GH-282 "Vibe Assistant Usability Verbesserung"

**Summary**

All four ticket requirements are implemented in the supplied change set and are backed by meaningful browser-test assertions. Layout preferences are correctly separated (`localStorage`) from the open/minimized/closed state (`sessionStorage`), full-screen mode is scoped to the open state and Escape only exits full-screen, the link-closure bug is genuinely fixed, external links keep `target="_blank"` with `rel="noopener noreferrer"`, DE/EN strings are complete, and no production data or secrets were found. Repository docs and the required German Trillium page are present. No Critical, High, or Medium issues remain.

Finding counts: Critical 0 · High 0 · Medium 0 · Minor 2 (optional suggestions).

**Acceptance criteria and evidence**

| Criterion | Status | Evidence |
|---|---|---|
| Assistant window movable between bottom-right / bottom-left | PASS | `bin/web/nova-chat.js:181-183` (`data-nv-chat-position`), `:262-284` (side state), `:1044`; CSS `bin/web/nova.css:2649-2653`, mobile `:2669`; tests `tests/browser/test_chat_ui.py:773-796`. Implemented as a toggle, with the no-drag limit documented in `docs/features/GH-282.md:88-93` — acceptable for the wording "between right and left". |
| Full-screen toggle analogous to focus mode; Escape returns to window | PASS | `nova-chat.js:184-187`, `:272-288`, `:1045`, `:1047-1050`; CSS `nova.css:2654-2666`, `:2674-2684`. Tests `:798-839` assert the panel actually fills the 1400×900 viewport, and `:881-905` assert Escape restores `window` without closing the conversation (`state in ("open","min")`). |
| Follow-up questions with answer options answerable in the chat | PASS | Existing question card logic retained unchanged (`nova-chat.js:634-718`: option buttons, free-text field, `POST /api/questions`); test `:627-682` verifies option index/text and free-text answers are persisted. |
| Buttons/links to existing views; direct project and agent navigation | PASS | `chatSafeLink()` `nova-chat.js:876-883`, `chatLinkNode()` `:890-909` renders `a[data-nv-chat-link][data-nv-chat-nav].nv-chat-nav`, navigation via `NV.navigate` (`nova-core-shell.js:34`); CSS chip style `nova.css:2548-2568`. Tests `:909-952` (chip markup, external exclusion) and `:954-996` (project and agents views + hashes). |
| Persistence separation (layout `localStorage` vs. state `sessionStorage`) | PASS | Keys and helpers `nova-chat.js:28-32`, `:233-260`; applied at boot `:1098`. Test `:841-879` reloads and confirms side/size survive. Code inspection confirms state still uses `sessionStorage`. |
| Full DE/EN localization, including new controls | PASS | New keys in both tables `nova-chat.js:77-80`, `:122-125`; `setAttrTx` registration via `chatSetSide/chatSetSize` `:262-280` ensures retranslation on language switch. Supplied i18n-coverage run: 3 tests OK. |
| Closure bug actually fixed | PASS | Baseline `nova-chat.js:832-845` used function-scoped `var link` inside the click handler. Fix copies the value into a per-call local (`var target = link.href`, `nova-chat.js:890-908`), so each handler navigates to its own href. |
| External-link safety and Markdown/question regressions | PASS | `nova-chat.js:896-899` sets `target="_blank"`, `rel="noopener noreferrer"`; only http(s)/mailto allowed (`:879-882`), disallowed schemes stay plain text. Test `:944-951` excludes external links from nav chips. Markdown/highlighting/no-reasoning assertions remain in `:527-594` and passed in the supplied 15-test run. |
| Manifest and documentation | PASS | `docs/import-manifest.json:2-11` GH-282 entry; byte counts/SHA-256 for both program files at `:2765-2769` and `:2865-2869`. Living doc `docs/features/current/support-chat.md:18-34,69-80,107-117`; delivery record `docs/features/GH-282.md`. German Trillium note `VL7XO0yZDTNS` ("GH-282 Vibe Assistant Usability Verbesserung") describes scope, changes, how-to and evidence. |
| No secrets / production data | PASS | Scanned all changed files; only isolated fixture token handling in tests (`:182-200,337,414`), example domain `vibe.example.org`, and temp dirs. No credentials, real paths, or model charges introduced. |

**Required fixes**

None.

**Optional suggestions (non-blocking)**

- **Minor** — `tests/browser/test_chat_ui.py:30-32` and `:909-952`: the fixture comment still says multiple links in one paragraph "currently" resolve to the last href, and no test puts two internal links in the same paragraph. The production fix is verified by code inspection, but this distinct failure mode has no regression case and the comment is now misleading. Suggestion: place two internal links in one paragraph in `REPLY_TEXT` and assert each anchor navigates to its own target; update the comment to state the bug was fixed.
- **Minor** — `bin/web/nova-chat.js:1047-1050`: the global Escape listener resets a persisted `full` preference even when the chat is closed or minimized. Harmless, but guarding with `NV_CHAT.state === 'open'` would avoid changing a stored preference on an Escape meant for other UI.

**Verification limits**

No shell/Git tool was available in this reviewer session (shell access was rejected and no Git tool is exposed), so I could not execute `git diff 60fe145 -- .` or `git status --short` myself. I reviewed the complete current contents of every listed change-set file directly and compared the two program files against the adjacent `<worktree>-baseline` copy. The check results in the handoff (15 browser tests OK, 3 i18n tests OK, `verify.sh package` Exit 0, `verify.sh full` BASELINE-OK Exit 0) are coordinator-supplied evidence, not independently reproduced here; manifest hashes were not recomputed. No production systems or paid model calls were touched.

Verdict: PASS
