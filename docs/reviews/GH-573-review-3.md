# GH-573 review round 3

## Scope and evidence

Follow-up to `docs/reviews/GH-573-review-2.md`. I inspected the current uncommitted change set on `feature/korbat/gh-573` against `d6dcf79`, concentrating on the post-round-2 fixes, current source scans, and documentation/manifest alignment. This was read-only; I did not rerun tests.

Supplied, not independently reproduced: 176 focused tests OK across the four affected modules and helper tests, 816 tests OK across the 17 cleanup-flag modules, `quick` and `package` exit 0, and 38 documentation/manifest/repository-hygiene tests OK. The prior authorized 4997-test `full` run predates these narrow test-fixture-only fixes; the supplied focused and gate evidence is proportionate, so another full run is not required.

## Round-2 blockers resolved

- **Class-level fixture cleanup:** All three registrations now call the shared helper with the fixture as an argument:
  - `tests/unit/test_session_continue.py:126`
  - `tests/unit/test_sessions_cli.py:109`
  - `tests/unit/test_ui_language_consistency.py:486`

- **Nested retry removed:** `tests/unit/test_vibe_paths.py:885-903` now calls `cleanup_temporary(self.tmp)` once. The outer three-second `while True`/`except OSError` loop is gone. `tests/unit/fixture_support.py:49-68` solely owns the monotonic deadline and retries only `ENOTEMPTY`; `tests/unit/test_fixture_support.py:35-79` continues to assert transient retry, persistent-error propagation, and immediate non-`ENOTEMPTY` propagation.

- **Strict cleanup scans:** My current-tree scans found zero `ignore_cleanup_errors` occurrences under `tests/unit`. The only `.cleanup()` calls are the helper’s own `tmp.cleanup()` and unrelated product `self.adaptor.cleanup(...)` calls in `test_local_remote.py`. No direct temporary-directory cleanup or additional `ENOTEMPTY` retry implementation remains outside `fixture_support.py`. Thus removing the constructor flag now allows the shared helper’s strict behavior to take effect.

- **Explicit scope and documentation:** The unit-only boundary is stated consistently in `docs/features/GH-573.md:84-90`, `docs/features/current/verification.md:45-55`, and the GH-573 manifest entry at `docs/import-manifest.json:125`. `.vibe/project.env:31` confirms `VERIFY_TESTS='tests/unit'`, while `docs/features/current/verification.md:214-218` documents browser tests as separate. `git diff d6dcf79 -- tests/browser` is empty, so the boundary does not silently narrow or alter browser coverage. The manifest’s prospective file list covers the package changes plus the coordinator-owned round-3 report.

- **Optional round-2 wording suggestion:** `docs/known-issues.md:27-49` now distinguishes the environment-dependent focused dead-owner failure and historical `ENOTEMPTY` from the supplied green configured full run.

## Optional suggestion — Minor

The browser scope metrics are off by one. Current scans find **44** direct `TemporaryDirectory` cleanup calls in **24 files** and **39** `ignore_cleanup_errors=True` constructors in **23 files**, whereas `docs/features/GH-573.md:87` says 43 calls and `docs/import-manifest.json:125` says 43 calls/38 flag occurrences. This does not change the explicit browser exclusion or any behavior, but the counts should be corrected for documentation accuracy.

No Critical, High, or Medium finding remains.

Verdict: PASS
