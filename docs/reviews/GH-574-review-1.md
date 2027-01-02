# GH-574 independent review — round 1

## Change set and evidence reviewed

Starting commit and current HEAD are `6433999`. `git status --short` shows the eight reported modified files plus untracked `docs/features/GH-574.md`. I inspected the complete diffs against `6433999`, the untracked feature record, the ticket, ADR, relevant SPEC provisions, and surrounding implementation/tests. The planned review file is absent as expected and is not treated as a defect.

This was a read-only review; I did not run tests. The following results are **supplied evidence**, not independently reproduced:

- Unit: 161 tests OK, 1 skip; browser chat suite: 42 tests OK.
- Authorized full verification: exit 0, 5005 tests, 128/128 modules, no failed modules.
- Post-documentation checks: manifest 143 files OK, 30 documentation/import/code-quality tests OK, and `verify.sh quick` exit 0.
- Tester red-before-implementation runs and tester ownership are supplied attestations; their chronology and separation are **NOT VERIFIED independently** from the repository diff.

## Blockers

### 1. Medium — A persisted T13 retry is derived as `stop_failed`, not `stopping`

**Locations:** `src/vibe/vibe_chat.py:490-496`, `src/vibe/vibe_chat.py:1327-1343`, `docs/adr/chat-job-lifecycle.md:214`, `docs/adr/chat-job-lifecycle.md:225-237`, `tests/unit/test_chat.py:891-952`, `tests/unit/test_chat.py:5378-5412`.

A successful retry/takeover sets `state="stopping"` and `stop_reason="cancel"` and persists the job, but `_acquire_stop` does not clear the previous `code="job.stop_failed"`. The resulting valid persisted record is therefore:

```text
state="running", stop_reason="cancel", code="job.stop_failed"
```

`_job_status` gives `code` precedence and returns `stop_failed`. This directly contradicts the existing ADR state table at line 214, which explicitly allows `code` still to show `job.stop_failed` during a retry, and makes the new derivation note internally inconsistent.

The existing retry test captures this persisted record at `tests/unit/test_chat.py:935-938` but never checks its derived public status. The new tests cover `stopping` only with an empty code and classify every `job.stop_failed` plus reason as `stop_failed`, so they miss the ambiguity.

**Impact:** A persisted/fresh reader can show the retry hint and stop polling while the stop is actually still in progress, instead of showing `stopping` and continuing active polling. This violates the required logical-status derivation and ADR consistency.

**Required fix:** Make the persisted T13 representation unambiguous without changing the schema—normally by clearing stale stop-failure `code`/`message`/`params` when a stop acquisition successfully enters `stopping`—and align the ADR state/T13 text. Add a contract test that independently reads the persisted retry record and expects `status="stopping"`, while retaining T12/T14 `stop_failed` and T15 terminal-error coverage. If stale code must remain, the current fields cannot distinguish T13 from T12/T14 and the ADR needs an explicit architectural resolution rather than the present contradictory rules.

### 2. Medium — Saved-open terminal/`stop_failed` sessions still receive an extra automatic session GET on boot

**Locations:** `bin/web/nova-chat.js:1435-1444`, `bin/web/nova-chat.js:596-599`, `docs/features/current/support-chat.md:85-97`, `docs/features/GH-574.md:51-56`, `tests/browser/test_chat_ui.py:1684-1732`.

The boot response first calls `chatApplySession(data)`, which installs the returned terminal or `stop_failed` job. If the saved UI state is `open`, the same callback then unconditionally calls `chatLoad()` at line 1444, issuing another `GET /api/chat?session=...`.

That second request is neither made while `running`/`stopping` nor an active-to-non-active completion refresh. It also contradicts the documentation that opening an already non-active session performs only the initial load. The no-periodic-polling test covers selection, but the reload/open tests do not count requests, so the supplied green browser run does not exercise this path.

**Impact:** Every saved-open reload of a terminal or `stop_failed` session performs an additional automatic session GET after the terminal status is already known, contrary to the polling acceptance criterion.

**Required fix:** Remove the redundant post-boot `chatLoad()` and use the already applied boot response; start the active-only timer and refresh questions as needed. Add request-count coverage for saved-open reloads of terminal and `stop_failed` sessions, asserting one initial load and no subsequent automatic session GETs.

### 3. Medium — Unknown and empty states violate the documented six-value public `status` contract

**Locations:** `src/vibe/vibe_chat.py:487-496`, `src/vibe/vibe_chat.py:543-544`, `bin/web/nova-chat.js:373-385`, `bin/web/nova-chat.js:464-470`, `docs/adr/chat-job-lifecycle.md:225-227`, `docs/adr/chat-job-lifecycle.md:492`, `docs/features/current/support-chat.md:196-204`.

For any state other than the explicitly handled values, `_job_status` returns the raw value. Consequently, an empty or unknown persisted state produces `status=""` or an arbitrary string. Empty and unknown states are supported inputs: migration defaults missing state to `""`, and the ADR says unknown values are preserved and treated as non-running.

The new ADR and living documentation nevertheless promise that public `status` is one of the six logical states. The JavaScript also trusts any non-empty `status` and has no defined status-text/button branch for these values; it falls into the no-job/empty-message behavior. No new test defines this edge behavior.

**Impact:** Supported partial/legacy records can produce an undocumented public enum value and undefined UI status behavior, leaving code, API documentation, and tests inconsistent.

**Required fix:** Define and test the unknown/empty contract across server, UI, ADR, and living documentation. Either normalize these records to a safe member of the six-state model with defined UI behavior, or explicitly document and test an out-of-model pass-through/no-job exception; the current unconditional six-value documentation is inaccurate.

## Supported criteria and remaining evidence

- **Six UI mappings and per-state tests:** The six branches, localized texts, send/cancel behavior, and named browser tests are present at `bin/web/nova-chat.js:434-471` and `tests/browser/test_chat_ui.py:1289-1571`. This supports the valid six-state UI mappings, subject to the derivation blockers above.
- **Excluded UI scenarios removed:** Background/terminal slow polling, late-reply hint, refresh button, and focus/visibility listeners are removed from `nova-chat.js`; no leftover support-chat UI references were found under `bin`. The replaced browser tests assert the inverse contracts and static absence.
- **Active polling and completion refresh:** Apart from the boot path in finding 2, timer GETs are gated to `running`/`stopping`, and the sequence-guarded active-to-non-active branch at `bin/web/nova-chat.js:821-847` initiates one nested completion request. Running and stopping browser tests cover this behavior.
- **`stop_failed` retry:** The distinct hint, `Erneut abbrechen`/`Cancel again`, cancellable gating, and non-cancellable recovered-job behavior are implemented and covered at `tests/browser/test_chat_ui.py:1335-1483`.
- **Schema and ordinary derivations:** The persisted field set remains unchanged, `_public` only adds `status`, compatibility `state` projection remains intact, and ordinary six-state plus preserved-`stop_reason` error cases have unit coverage. Existing T15 reconciliation coverage complements the new synthetic terminal-record test.
- **Assertion quality:** I found no weakened assertion for behavior that remains required. Removed GH-475 assertions targeted behavior this ticket explicitly removes and were replaced with absence/no-polling contracts.

## Optional suggestion

- **Minor — evidence chronology:** `docs/features/GH-574.md:83-96` and `docs/import-manifest.json:18` should state that the authorized full run preceded the final feature/README/manifest additions and record the supplied post-documentation 30-test result alongside the earlier 22-test run. This would make the final evidence chronology explicit; it is not a request to repeat the full suite.

Verdict: CHANGES REQUIRED
