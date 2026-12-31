## Review — GH-544 (round 1)

**Change set reviewed:** uncommitted working-tree diff against `f4403b2` plus untracked `docs/features/GH-544.md` (13 files, 716 insertions / 30 deletions). All changed files were inspected: `src/vibe/vibe_issues.py`, `src/vibe/vibe_web.py`, `bin/web/nova-project-actions.js`, `bin/web/i18n-de-2.js`, `bin/web/i18n-en-2.js`, `tests/unit/test_github_issues.py`, `tests/browser/test_work_ui.py`, docs, and `docs/import-manifest.json`. No existing test lines were removed or weakened (`git diff --numstat` shows insertions only in both test files).

### Acceptance criteria — supported by evidence

- **AC 1 / AC 3 (auto reopen on remote reopen, label derivation, re-close → done):** `sync_issues()` records `github_closed=True` when it observes a closed issue (including an already-`done` ticket), and recognizes the legacy `GitHub-Issue #<n> geschlossen` marker in `test`. On the next sync with the issue `open`, it derives `remote_state` via `_state_from_labels` (`in-progress` > `ready` > `draft`), sets `github_closed=False`, counts `updated`, and leaves proof fields untouched. `_ticket_number()` now resolves both `github` and `GH-<n>` links. Label-only changes on a never-closed observed issue keep `done` (GH-48 protection). Unit coverage: 6 new `IssuesSyncTest` cases covering ready/in-progress/draft, observed close, legacy marker, GH-ID-only link, label-only protection, and repeated close→reopen→close→reopen cycles with assertions on `commit`, `test`, `costs`, `sessions`, stats keys/counts, and no spurious PATCH.
- **AC 2 (explicit reopen action, proof preservation, remote alignment):** `reopen_ticket()` accepts only `done` tickets, preserves `commit`/`test`/`costs`/`sessions`, clears `github_closed`, sets local `open` when unlinked or sync disabled, and otherwise GETs the issue, derives target state from labels, PATCHes `state=open` with normalized labels, then writes local state only after the PATCH succeeds. `vibe_web.py` wires `action=reopen` in both `_post_ticket` and `_post_feedback`; `action=state` on a `done` ticket remains rejected. `nova-project-actions.js` adds `ticket-reopen` in the `done` branch alongside the proof notice, posts to the correct endpoint by `kind`, and closes/re-renders the context on success; both i18n files carry `Ticket wieder öffnen` and `Ticket wieder geöffnet`. Unit coverage: 9 new `DoneTicketReopenApiTest` cases (both endpoints, 3 label-derived states, disabled sync, PATCH failure, 404, non-done refusal) with proof-preservation and follow-up sync assertions.
- **AC 4 (done protection preserved):** Existing `vibe_tickets.update` / `normalize` done invariants unchanged; assignee cleanup now also uses `_ticket_number()` while still skipping `done` records. No existing tests modified.
- **AC 5 (test coverage):** Unit flow close→sync→reopen→sync is covered for `ready`, `in-progress`, and `draft`; browser test `test_done_ticket_detail_reopen_button_reopens_ticket` checks notice, absence of edit controls, exact button label, store state/open card placement, and preserved `commit`/`test`.

**Supplied verification (coordinator-reported, not run by this reviewer):** `verify.sh quick` → exit 0 (143 manifest files, syntax, no secrets); `verify.sh package` → exit 0; `verify.sh full` → exit 0, `VERIFY_RESULT: mode=full tests=4785 failed_modules=1 baseline_ok=1 env=head_of_vibe` with `tests.unit.test_run_autostop` baseline-accepted (`BASELINE-OK`); focused unit/browser runs green. Manifest hashes for the five imported program files are consistent with the passing `quick` check; `docs/reviews/GH-544-review-1.md` is listed only in the work-package `dateien` list, matching existing entries, and is expected to be added after this report.

### Findings

#### Medium — inaccurate verification evidence in ticket doc

- **Location:** `docs/features/GH-544.md`, "Verification" table, row `bash scripts/verify.sh full`.
- **Observation / impact:** The doc claims "`Exit 0, fully green: VERIFY_RESULT: mode=full tests=4785 failed_modules=0 (126/126 modules)`", while the actual observed full run on the final state was `failed_modules=1 baseline_ok=1` (baseline-accepted `tests.unit.test_run_autostop`, i.e. `BASELINE-OK`, not fully green). This misstates the gate result and conflicts with the project's requirement to report verification results accurately; the same file correctly says "No baseline entries were changed."
- **Required fix:** Correct the row to record `Exit 0, BASELINE-OK: VERIFY_RESULT: mode=full tests=4785 failed_modules=1 baseline_ok=1 env=head_of_vibe` and note the baseline-accepted `tests.unit.test_run_autostop` module. No production code change needed.

No Critical or High findings; no optional suggestions.

Verdict: CHANGES REQUIRED
