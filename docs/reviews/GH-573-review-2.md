# GH-573 review round 2

## Scope and evidence

Reviewed the current uncommitted change set on `feature/korbat/gh-573` against `d6dcf79`: 108 modified files and five new files. The coordinator-owned `docs/reviews/GH-573-review-2.md` is not yet present, as expected. This was a static, read-only review; I did not rerun tests.

Supplied evidence, not independently reproduced: focused `test_fixture_support`/`test_verify_script` 80 tests OK; authorized `verify full` exit 0 with 4997 tests and 128/128 modules green; subsequent `quick` exit 0 and 118 documentation/manifest/helper tests OK; and the captured non-verbose `SKIP` line. Real kernel namespace behavior remains **NOT VERIFIED** in this environment because the supplied runs skip those cases.

## Medium — Scope 2: shared cleanup for all fixtures remains incomplete

The mechanical sweep missed class-level cleanup registration:

- `tests/unit/test_session_continue.py:126`
- `tests/unit/test_sessions_cli.py:107`
- `tests/unit/test_ui_language_consistency.py:485`

All three still use `cls.addClassCleanup(cls.tmp.cleanup)`, so these fixtures bypass `cleanup_temporary` and its retry/deadline behavior. The first file was otherwise migrated, demonstrating that the sweep did not cover `addClassCleanup`.

Additionally, `tests/unit/test_vibe_paths.py:901-910` retains an outer `while True`/`except OSError` retry loop around `cleanup_temporary(self.tmp)`. Consequently:

- Non-`ENOTEMPTY` errors are retried by the outer loop instead of propagating immediately as the shared helper promises.
- The outer three-second deadline no longer bounds `ENOTEMPTY` retries, because the helper now uses its own default 180-second deadline internally.

This leaves round-1 finding 3 open and contradicts the completion claims in `docs/features/GH-573.md:28-35,73-80,158-162`, `docs/features/current/verification.md:45-52`, and the GH-573 manifest entry’s “no retry copy remains” assertion. A green happy-path full run does not exercise these failure paths or prove call-site completeness.

**Required fix:** migrate the three class cleanups to `cls.addClassCleanup(cleanup_temporary, cls.tmp)`, reduce `WebConfigurationTest.tearDown` to one shared-helper call without the outer retry loop, and include `addClassCleanup` in the completion scan. Run the affected modules plus the helper tests and repeat the source scan for direct cleanup calls and nested retry loops.

The ticket still says “for all fixtures,” and no explicit scope amendment is present. Direct browser fixture cleanup also remains, for example `tests/browser/test_chat_ui.py:246` and `tests/browser/test_settings_ui.py:431`. Either migrate the intended remaining scope or record an explicit unit-only amendment; then align the feature documentation and manifest rather than silently narrowing the wording.

## Round-1 findings resolved

- **Scope 4 — timeout forwarding:** Resolved. `scripts/verify_engine.py:340-379` captures the inherited raw `VIBE_TEST_TIMEOUT`, strips other `VIBE_*` variables, and restores only the timeout and sandbox marker. The full runner passes that environment through to module processes. `tests/unit/test_verify_script.py` now exercises forwarding with instance isolation and proves an absent value is not invented; the supplied 80-test focused run is green.
- **Scope 3 — skip before fixture setup:** Resolved statically. `tests/unit/env_support.py:244-276` sets real unittest skip attributes at decoration time. The Assistant bwrap test methods are individually guarded, so their `REAL_BWRAP=None` setup is not entered when unavailable. `tests/unit/test_fixture_support.py:186-254` covers the would-raise setup, class decorator path, and visible IDs; supplied output confirms the non-verbose protocol.
- **Minor — probe cache:** Resolved as requested. `tests/unit/env_support.py:140-187` caches successes only, keyed by resolved bwrap path for process lifetime with `cache_clear()` invalidation; failures and timeouts are retried. `test_fixture_support.py:286-335` covers both behaviors.
- **Minor — stale known-issues cross-reference:** The former “documented above” reference is gone.

No new finding on the unchanged chat line-count/transition-coverage work from round 1.

## Optional suggestion — Minor

`docs/known-issues.md:37-39` still says in the present tense that `test_settings` is not green in `full` and that `full` exits 7, while the supplied current full run is green. As a non-blocking documentation suggestion, mark that impact as historical/environment-specific or update it with the current evidence.

Verdict: CHANGES REQUIRED
