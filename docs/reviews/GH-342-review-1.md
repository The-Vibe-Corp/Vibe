# Independent Review — GH-342

**Worktree:** `vibe-GH-342-d77_y46x` (branch `feature/m0p/gh-342`, starting commit `28e6d81`)
**Ticket:** GH-342 — *vibe assistant button is only visible after page refresh*

## Method

Read-only inspection of the changed files against the sibling `-baseline` checkout, the ticket JSON, `docs/features/current/support-chat.md`, and related server/UI call paths. No files were changed or committed; browser suites were not rerun. Test and gate results below are **supplied evidence**, not independently re-executed by this reviewer.

## Contract verification

| Area | Result | Evidence |
|---|---|---|
| UI assignment path | PASS | `bin/web/nova-agents.js:278-288` saves the `vibe` role and passes the fresh `vibe_agent` status to `NV.applyVibeAgentWarning`; `bin/web/nova-core-shell.js:165-171` detects the changed name and calls `NV.chat.refresh()`, which resolves `/api/chat` and reveals the launcher (`bin/web/nova-chat.js:1085-1098`). |
| Setup / wizard creation | PASS | `bin/web/nova-setup.js:3181-3183` and `bin/web/nova-agents.js:701-705` call `NV.refreshVibeAgentWarning()` after creation; that updates the tracked name and triggers the chat refresh. |
| External role change / poll | PASS | `bin/web/nova-core-shell.js:969-974` already calls `NV.refreshVibeAgentWarning()` every 5 s while visible; `applyVibeAgentWarning` refreshes on name change or when a name exists while the chat is unavailable (`:165-171`). Tested by `tests/browser/test_chat_ui.py:549-585`. |
| Removal / hide path | PASS (with minor caveat below) | A refresh receiving `available: false` (or `ok: false`) calls `chatSetUnavailable()` and `chatSetState('closed')` (`bin/web/nova-chat.js:1088-1093`), hiding the root (`:468-475`) and clearing persisted open state. A successful external role removal is reconciled by the poll. |
| Preserve open session | PASS | When `NV_CHAT.available` is already true, `chatRefresh()` returns before calling `chatApplySession`, so session/messages/timer are untouched (`bin/web/nova-chat.js:1095`). Documented in `docs/features/current/support-chat.md:15-19`. |
| Fetch error handling | PASS | Fetch rejection keeps an available chat and never hides it (`bin/web/nova-chat.js:1099-1101`). For additions, the shell poll retries because `recover` stays true while a name exists and the chat is unavailable (`nova-core-shell.js:169-171`). |
| Minimality / regressions | PASS | `nova-chat.js` changes are additive at `:1076-1107`, `:1110-1114` and replace the boot condition with the equivalent shared helper (`:1078-1080`, `:1137-1141`); core chat logic is byte-identical to baseline. Shell change is confined to `NV.applyVibeAgentWarning`/name tracking (`:159-173`). Setup/wizard changes add one guarded call each. |
| Test adequacy | PASS | Both new tests exercise the real launcher via real UI assignment (`test_chat_ui.py:491-547`) and an external `profiles.json` change (`:549-585`), assert no reload via a window marker, and use contract-level visibility rather than JS internals. Existing hidden/visible tests remain. |
| Docs accuracy | PASS | `docs/features/current/support-chat.md:15-19,153-155`, `docs/features/GH-342.md:8-44`, and `docs/features/README.md:238` accurately describe the implemented paths and supplied verification. |
| Manifest consistency | PASS | GH-342 entry lists exactly the nine changed/added files (`docs/import-manifest.json:3-17`); program-file byte/SHA entries refreshed (e.g. `bin/web/nova-chat.js` at `:3784-3788`, `nova-agents.js` `:3774-3778`, `nova-core-shell.js` `:3794-3798`, `nova-setup.js` near `:3896`). Supplied `verify.sh quick` reports 141 files match. |
| Scope discipline | PASS | No unrelated source changes; green/red evidence corresponds to the ticket contract, and noted failures are documented pre-existing/unrelated. |

## Blockers

None.

## Optional minor suggestions

1. **Removal retry after a transient `/api/chat` failure** — `bin/web/nova-core-shell.js:165-171` only triggers refresh when the name changes or when a non-empty name exists while the chat is unavailable. If an external role removal is observed and that single refresh request fails transiently, `chatRefresh()` deliberately keeps the chat available (`bin/web/nova-chat.js:1099-1101`), and later polls see an unchanged empty name with `recover === false`, so no retry occurs until another role transition or reload. Impact is low because clicking the stale launcher calls `chatLoad()` → `chatApplySession()` which hides it when the API reports `available: false` (`nova-chat.js:477-488`, `:418-423`). A symmetric condition (refresh when `!name && NV.chat.available()`) would make reconciliation self-healing.
2. **Coverage of hide/preserve paths** — The new browser tests prove the visibility transition after UI assignment and polling, but do not exercise the removal-to-hidden transition or the “refresh while open keeps the session” guarantee. Optional additional regression cases could pin those behaviors.
3. **Review link target** — `docs/features/GH-342.md:49` links `docs/reviews/GH-342-review-1.md`, which does not exist yet in the worktree. This is expected to resolve when the coordinator saves this review at that path; no action needed if saved there.

Verdict: PASS
