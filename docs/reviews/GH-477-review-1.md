# GH-477 Independent Review — Round 1

## Change set and evidence

Reviewed the complete uncommitted change set on `feature/korbat/gh-477` against starting commit `2cc4afd`: all 13 modified files listed in the assignment plus the untracked `docs/features/GH-477.md`. I read the ticket, `SPEC.md`, both applicable `AGENTS.md` files, the relevant living documentation, production code, and test changes. The worktree status matches the supplied scope.

Reviewer-observed `git diff --check 2cc4afd` was clean. Per the read-only assignment, I did not run tests; all test results below are **supplied evidence**, not independently rerun.

## Satisfied criteria

- **Before sending: run-agent target and result location are recognizable.**  
  `assist_preflight` and `assist_barrier` create their questions with `origin="run"` (`src/vibe/vibe_packages.py:1193-1202`, `1381-1389`). Chat and shared cards render the badge, explicit “not the chat” target note, and an encoded project Output link only for that origin (`bin/web/nova-chat.js:921-942`, `bin/web/nova-widgets.js:526-552`). Non-run cards remain unmarked. The new chat, inbox, and activity browser tests exercise these visible pre-answer markers and the unchanged plain-card behavior.

- **After completion/progress: visible through chat status or the Output link, without a fabricated chat answer.**  
  A successful run-question answer replaces the card with a distinct `role="status"` notice in `[data-nv-chat-questions]`, outside `[data-nv-chat-messages]`, and retains the Output link (`bin/web/nova-chat.js:993-1029`). Question polling reconciles only question cards, so the notice survives subsequent polls (`bin/web/nova-chat.js:1043-1059`). The existing Output view provides live progress and completion; the new notice does not falsely claim that the run itself has completed. The browser test checks the saved answer, status and link, persistence across polling, unchanged chat messages, and absence of any answer-triggered `POST /api/chat` (`tests/browser/test_chat_ui.py:1893-1985`).

- **No mixing with `/api/chat` sessions.**  
  `chatAnswerQuestion` still sends only `{action: "answer", ...}` to `/api/questions`; its success path calls only question refresh, not chat send/session APIs (`bin/web/nova-chat.js:1011-1029`). The status is DOM-local rather than a persisted chat message, consistent with the documented limitation in `docs/features/GH-477.md:83-93`.

- **Backward compatibility, validation, and rendering safety.**  
  The optional `origin` argument was appended to `create`, defaults to `""`, and legacy records receive the same default when loaded (`src/vibe/vibe_questions.py:114-169`, `189-239`). Stored non-string or overlong origins are rejected and skipped by `open_questions`; answering leaves the original record and origin unchanged. Unit tests cover storage, legacy loading, malformed records, API exposure, answer preservation, and both run-question producers. New UI content is constructed through `el()` text nodes, and project names are passed through `encodeURIComponent` before being placed in the hash link. No HTML injection or unsafe URL scheme was introduced.

- **Localization, tests, documentation, and scope.**  
  German and English entries exist in both relevant `VIBE_I18N.extend` blocks. The post-answer notice has status semantics, and all new controls retain semantic button/link elements. Test changes are additive; the existing browser helper was extended without weakening prior assertions. `support-chat.md`, `work-packages.md`, the feature index, `GH-477.md`, and the manifest work-package entry accurately describe the implementation and its DOM-local limitation. The manifest lists every changed file, including the new feature document.

## Supplied verification

The supplied test-first evidence records intended red runs before implementation, followed by green focused unit and browser cases. Also supplied: 140 focused unit tests OK, existing and new focused browser tests OK, manifest check OK, documentation/code-quality tests OK, `verify.sh quick` Exit 0, and `verify.sh package` Exit 0. The authorized final `verify.sh full` was fully green: **4971 tests, 127/127 modules, zero failures**. Browser suites are not part of `full`, but the relevant focused browser results were supplied separately. No material evidence gap remains.

## Blockers

None. No Critical, High, or Medium finding remains.

## Optional suggestions

1. **Accessibility:** Associate each free-text input with its run-target note using a unique `aria-describedby` ID (`bin/web/nova-chat.js:930-988`, `bin/web/nova-widgets.js:539-637`). This would ensure screen-reader users who jump directly to the input also encounter the warning; it is not required for the visible acceptance criterion.
2. **Documentation hygiene:** After this review is saved, replace “Independent review pending” in `docs/features/GH-477.md:79-81` with the review link and add the supplied final full-run result to the verification section.

Verdict: PASS
