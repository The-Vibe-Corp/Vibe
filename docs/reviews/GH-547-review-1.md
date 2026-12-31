# Review — GH-547 (round 1)

**Change set reviewed:** complete working tree against starting commit `7f3a519` on `feature/korbat/gh-547`: six modified files plus new untracked `docs/features/GH-547.md`. Runtime `TICKET-GH-547.json` was excluded. There is no change-set scope gap. I inspected the source, test, documentation, and manifest changes directly and did not run tests. Read-only `git diff --check 7f3a519` was clean. All test results below are **supplied evidence**, not reviewer-run results.

## Acceptance criteria

### Fast Home rendering — Supported

- `bin/web/nova-home.js:25-29` starts `GET /api/setup` independently and awaits only projects, types, and roots before rendering.
- `bin/web/nova-home.js:432-465` installs the Home DOM before applying the setup result asynchronously, so the setup request no longer holds the render promise open.
- The additive browser regression at `tests/browser/test_home_ui.py:426-527` genuinely holds `/api/setup` pending, verifies project cards and the new-project form render meanwhile, then releases a setup payload and checks progress, six ordered chips, and the continue button.
- Supplied evidence includes the intended red run before implementation, the focused green run, and all 10 `AP22HomeTest` tests passing afterward. Existing assertions were not weakened.

### Setup guide, dismissal, first-run redirect, and stale renders — Supported

- `bin/web/nova-home.js:159-206` preserves the static fallback and checks `nv-guide-dismissed` both when building the initial guide and before applying the asynchronous result.
- `bin/web/nova-home.js:457-462` uses `replaceWith`, preserving the guide's existing position; the fallback insertion also places it immediately after the projects section.
- `bin/web/nova-home.js:444-452` retains the first-run `POST {action: "seen"}` followed by `#/setup` navigation, with stale-token checks before applying setup state and after the POST.
- Setup failure resolves to `null`, leaving the static fallback intact. Dismissal during the pending request is respected by the storage check at line 454.
- Supplied `SetupUIBase.test_00_fresh_install_redirects_to_setup_only_once` passes, and the existing Home dismissal/reload coverage remains in the passing `AP22HomeTest` class.

### Documentation and package checks — Supported, with one documentation suggestion below

The living UI-shell documentation and GH-547 delivery record describe the implemented asynchronous behavior, and the feature index and import manifest contain the package entries. Supplied `verify.sh package` and final `verify.sh quick` both exited 0.

## Blocker

### Medium — Required full-gate acceptance is not established

**Location:** `docs/features/GH-547.md:45`; supplied unflagged `bash scripts/verify.sh full` result.

**Impact:** The full run exited 7 with three failure signatures absent from the baseline. Focused reruns passing and recording the failures in `docs/known-issues.md` are useful diagnostic evidence, but the project rules explicitly state that a known-issues entry does not waive a failing gate. Thus the required full verification remains **NOT VERIFIED**, even though no GH-547-changed module failed and the production change is frontend-only.

**Required correction:** Diagnose and resolve the unbaselined full-run failures through the project's verification process, then obtain an accepted final full result—green or `BASELINE-OK`—with any rerun authorized as required. Do not treat the focused reruns or known-issues entry as a substitute.

## Optional suggestion

### Minor — Separate the two documented failure mechanisms

**Location:** `docs/known-issues.md:107-109,117-118`.

The statement that **both** `test_project_guide` and `test_output_view_api` use real `/api/setup` probes is inaccurate: `test_output_view_api.py` contains no `/api/setup` request, and its reported failure is `ENOTEMPTY` during temporary-directory cleanup, not an HTTP timeout. This can misdirect future debugging. Describe the setup timeout and cleanup race separately, and limit the setup-timeout recommendation to the applicable fixture.

Verdict: CHANGES REQUIRED
