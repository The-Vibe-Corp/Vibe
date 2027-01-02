# GH-573 review round 1

## Review scope and evidence

Reviewed the complete uncommitted change set against `d6dcf79`: all 21 modified files and the four new files (`chat_support.py`, `fixture_support.py`, `test_fixture_support.py`, `docs/features/GH-573.md`). No production files under `src/` changed. I did not run tests; test results and coverage measurements are supplied evidence unless explicitly described as code inspection.

## Medium

1. **Scope 4 — `VIBE_TEST_TIMEOUT` is stripped by the configured verification runner.**
   `scripts/verify_engine.py:324-369` removes every inherited `VIBE_*` variable and restores only `VIBE_SANDBOX_ACTIVE`. Consequently, the variable read by `tests/unit/fixture_support.py:24-46` never reaches test-module processes during configured `package`/`full` runs; `test_gates` and cleanup silently use the 180-second default instead of the requested override. The supplied subprocess test proves only direct module import, not propagation through `verify.sh`.
   **Required fix:** explicitly preserve `VIBE_TEST_TIMEOUT` as test-only numeric configuration and add an end-to-end `test_verify_script` case proving that it reaches the check while instance-specific variables remain isolated.

2. **Scope 3 — missing bwrap now causes fixture errors instead of the previous visible class skip.**
   The class-level `@skip_bwrap` decorators were removed from `AssistantBwrapTest` and `AssistantChatProxyBwrapTest`, while the replacement method decorator runs only after `setUp`. On a host without bwrap, `REAL_BWRAP` is `None`; `tests/unit/test_assistant_integration.py:1623-1631` and `:1786-1797` assign it to `os.environ`, raising `TypeError` before the guard can print a skip reason. This regresses the previous behavior on non-Linux or bwrap-less hosts. The class branch in `tests/unit/env_support.py:223-227` also merely wraps methods and would not prevent `setUp` from running.
   **Required fix:** perform the shared availability check before fixture setup, using real class-skip semantics or an explicit shared `setUp` guard, and add a regression case with `REAL_BWRAP=None`.

3. **Scope 2 — "for all fixtures" is only partially implemented.**
   There is now one strict `cleanup_temporary` implementation (`tests/unit/fixture_support.py:49-68`), and no duplicated `ENOTEMPTY` retry loops remain. However, many fixtures still bypass it, including modified modules: `tests/unit/test_run_control.py:99-107,168-169`, `test_agent_management.py:149-150`, `test_web_api_security.py:1445-1451`, and `test_sandbox.py:115-120`. Notably, the server fixture associated with the still-documented `ENOTEMPTY` flake uses plain cleanup at `tests/unit/test_settings.py:373-383`; see `docs/known-issues.md:27-45`. Thus these fixtures do not share the new retry/deadline behavior, and the documentation quietly narrows the ticket's "all fixtures" wording.
   **Required fix:** migrate the remaining in-scope fixture cleanups, at minimum the affected unit server/child fixtures and the known flake, or obtain an explicit ticket-scope amendment and align the documentation.

## Minor suggestions

- `tests/unit/env_support.py:142-166` caches both successful and failed probes for the process lifetime. One transient five-second timeout under load therefore makes every later guarded test in that module skip. Consider caching successes only or retrying failed probes after a bounded interval, and document the cache lifetime/invalidation rule.
- `docs/known-issues.md:43` still says the `ENOTEMPTY` class is "documented above", although the referenced section was removed. Update that stale cross-reference.

## Supported criteria and supplied verification

- **Scope 1 and line-count/transition acceptance:** code inspection confirms 137 test methods at start versus 135 now; only the two identified source-contract tests were deleted, with the spawn test renamed. Exact-schema field-set assertions remain, so the removed token/`agent_tree` checks were redundant rather than weakened schema coverage. `test_chat.py` is 6301 lines versus 8895 at `d6dcf79` and 9847 at `ec77a7d` (36.0% reduction from the latter). The supplied `sys.monitoring` comparison reports identical covered line and branch sets—1316/1640 lines and 642 edges—and `docs/features/GH-573.md:81-119` maps every T1–T19 row to existing tests consistent with the ADR.
- **Cleanup implementation:** transient `ENOTEMPTY` is retried with a monotonic deadline; persistent `ENOTEMPTY` and other `OSError` instances propagate unchanged. Focused helper tests cover these semantics.
- **Guard implementation:** platform, nested marker, system-bwrap lookup, real PID-namespace probe, and explicit `SKIP <id>: <reason>` printing are centralized. Supplied focused output shows 22 explicit skips. **Real kernel namespace behavior is NOT VERIFIED in this environment**, as those cases skipped.
- **Timeout parsing:** positive finite overrides and fallback for empty, malformed, non-positive, and non-finite values are implemented and tested; the runner-propagation defect is finding 1.
- **Documentation/checks:** the feature record, living verification documentation, feature index, manifest work-package entry, and known-issues update are present. Supplied results are focused suites green, `quick` exit 0, `package` exit 0, and authorized `full` exit 0 with 4992 tests and 128/128 modules green. After that full run, only documentation and one comment changed; supplied follow-up evidence is `quick` exit 0 plus 27 manifest/documentation tests green, not another full run.

## Notes

`docs/import-manifest.json:31,34` already lists the absent review file and declares `(PASS)`. The coordinator must correct this to the actual review outcome before committing. Trilium was not invoked during this read-only review; repository documentation was inspected.

Verdict: CHANGES REQUIRED
