# GH-476 Independent Review — Round 1

## Change set and evidence

Reviewed the complete uncommitted change set on `feature/korbat/gh-476` against starting commit `739f032`:

- `src/vibe/vibe_chat.py`
- `tests/unit/test_assistant_integration.py`
- `docs/features/current/support-chat.md`
- `docs/features/current/security-sandbox.md`
- `docs/features/README.md`
- `docs/import-manifest.json`
- New, untracked `docs/features/GH-476.md`

The change set is established and entirely relevant to GH-476. I found no unrelated files or real secrets; credentials in tests are synthetic markers. Reviewer-observed `git diff --check 739f032` was clean.

I did not run tests, per the read-only assignment. Supplied results, not independently rerun: 15 `AssistantChatTest` tests OK in five repetitions; 162 integration/chat tests OK; 47 sandbox tests OK; 22 quality/documentation tests OK; manifest, syntax, secret checks and `verify.sh quick` green; final `verify.sh full` Exit 0 with 4908 tests, 126/126 modules and no baseline exception.

## Criterion assessment

- **V-AP2-6 — failed-run traceability:** Implemented through `job_start`, `sandbox`, and terminal `job_end` entries containing job ID, chat session, state, code, and duration. The CLI integration test at `tests/unit/test_assistant_integration.py:1036-1068` exercises `vibe assistant audit --json` for a non-zero exit. Provider error, timeout, cancellation, stream failure, spawn failure, and sandbox failure also have focused coverage. This is supported subject to the redaction blocker below.
- **Lifecycle and best-effort behavior:** `_finish` guards terminal transitions with `JOBS_LOCK` (`src/vibe/vibe_chat.py:1610-1628`), and synchronous start-failure paths emit `job_end` at lines 2414 and 2443. Stream errors gain job context at lines 2079-2088. Audit exceptions and unwritable paths have negative tests at `tests/unit/test_assistant_integration.py:1013-1034`. Existing stop/timeout/persistence tests were supplied as green. The specific natural-completion `job_end` visibility race is improved, but the broader ordering claim remains incomplete as described below.
- **No prompts or secrets; redaction preserved:** Lifecycle arguments contain no prompt or argv, and the successful-run test checks the complete audit file for its prompt markers. However, the no-secrets criterion is not fully satisfied because of Finding 1.
- **Test quality:** Tests operate at the integration boundary with fake processes and the real CLI dispatch. Existing assertions were not weakened; the shared `start` helper was only extended. Duration and exactly-one assertions could be stronger, but the principal evidence gap is the missing test-first record in Finding 3.
- **Documentation and manifest:** Living documentation and the new delivery record are present. The manifest contains the GH-476 entry and updated source byte count/SHA-256; the supplied manifest check passed for 143 files. Final full-verification documentation is stale, listed as an optional correction below.

## Blockers

### 1. Medium — Truncation before redaction can expose URL credentials

**Location:** `src/vibe/vibe_chat.py:1964-1969`, used for `job_end` at line 1992 and sandbox denial at line 2373.

`_short_reason` truncates to 200 characters before `vibe_audit.record` performs redaction. The established redactor deliberately scrub URL credentials **before** truncating (`src/vibe/vibe_audit.py:44-52`), but the new helper reverses that order.

For example, a reason consisting of 184 padding characters followed by `http://user:pass@host` is cut immediately before `@`. The resulting string ends in `http://user:pass`; the URL-credential regex then no longer matches, so the complete username and password reach the audit file. Cuts inside userinfo can likewise leak partial credentials.

**Impact:** Violates the explicit requirement that secrets remain out of the audit log and weakens the existing redaction contract for new lifecycle reasons.

**Required fix:** Do not slice before redaction. Either pass the compacted reason directly to `vibe_audit.record`, which already scrubs and then truncates, or explicitly scrub before applying any shorter limit. Add a regression case with credentials positioned at the truncation boundary for both `job_end` and sandbox-denial reasons. The current short provider-error test at `tests/unit/test_assistant_integration.py:855-893` does not exercise this path.

### 2. Medium — Terminal/audit ordering does not cover in-flight stream audits

**Location:** `src/vibe/vibe_chat.py:1610-1627` versus `src/vibe/vibe_chat.py:2076-2088`; contradictory claims in `docs/features/GH-476.md:46-52` and `docs/import-manifest.json:15`.

The new `job_end` write is correctly inside `JOBS_LOCK`, but tool and stream-error audit writes remain outside that lock. A concrete cancel/timeout interleaving is:

1. The monitor passes its stop check and finishes `_record_progress` or `_persist`, releasing `JOBS_LOCK`.
2. The stop thread finalizes the job, writes `job_end`, persists and publishes the terminal state.
3. The monitor resumes and writes its tool/error audit entry after the terminal entry.

A delayed audit write can therefore recreate or write into a runtime directory after a caller has observed cancellation/timeout and begun cleanup. The supplied earlier red/full-green cycle demonstrates improvement for the reported natural-completion `job_end` race, but does not cover this interleaving.

**Impact:** Post-terminal audit entries and cleanup races remain possible, while the new documentation claims monitor cleanup races are excluded.

**Required fix:** Synchronize in-flight monitor audit writes with terminal publication, using per-job audit/transition coordination or equivalent quiescence handling, and prevent new monitor audits once terminal transition begins. Add a deterministic blocked-audit regression for cancel and timeout. If this pre-existing stream-audit race is explicitly out of scope, narrow the new documentation and manifest claims instead of asserting that all monitor cleanup races are excluded.

### 3. Medium — Required test-first evidence is not supplied

**Location:** `docs/features/GH-476.md:61-73` and the supplied verification evidence.

The project requires changed testable behavior to be run red for the intended reason before implementation and green afterward. Only green results are supplied for the new lifecycle tests. The earlier failed full run is evidence for the subsequent cleanup-race fix, but not for the initial lifecycle implementation.

**Impact:** Test-first compliance is **NOT VERIFIED**; green tests alone do not demonstrate that the new cases distinguish the implementation from starting commit `739f032`.

**Required fix:** Supply the focused red-first results from the scratch baseline for the new lifecycle cases, or identify existing cases that failed for the intended reason, followed by the focused green run. No additional ticket-specific test file is needed.

## Optional suggestions

- **Minor — update final verification documentation:** `docs/features/GH-476.md:70-73` and `docs/import-manifest.json:15` still say the full run will be repeated externally, although the supplied final full run is Exit 0 with 4908 tests. Record that final result for an accurate handoff.
- **Minor — strengthen duration assertions:** `tests/unit/test_assistant_integration.py:667-673` accepts zero for every duration. The implementation at `src/vibe/vibe_chat.py:1957-1961` is correct by inspection, but the timeout test at lines 912-935 could also assert a plausible elapsed-time lower bound so a constant-zero regression would fail.

Verdict: CHANGES REQUIRED
