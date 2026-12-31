# GH-422 Review — Round 1

**Scope**

Independent read-only review of work package GH-422 (branch `feature/m0p/gh-422`, starting commit `28e6d81`, uncommitted change set) against `TICKET-GH-422.json`, the contract supplied in the assignment, and the project rules in `AGENTS.md`. I compared every claimed changed file with its start-state copy in `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-422-nfrl8fy9-baseline` (file-by-file version comparison, since this session's toolset has no shell/terminal, so no `git diff` and no test execution). I changed nothing.

**Contract verification (against the diff state)**

1. `src/vibe/vibe_verify_scripts.py` - `is_placeholder`/`placeholder_keys` exist (lines 181-194; trimmed, non-empty, case-sensitive `TODO`), `PLACEHOLDER_MESSAGE_DE/EN` are the single sentence source (26-32), `validate()` returns the core sentence (197-204), `status()` delegates (171-178), `package_check` evaluates package **and** full (259-270), `view()` exposes `placeholders` (298). Matches.
2. `src/vibe/vibe_packages.py:910-941` - placeholder errors per set level in order quick→package→full with `<KEY> (.vibe/project.env): <sentence>`; the presence error is emitted only when neither package nor full is set after strip; both existing DE/EN presence strings are byte-identical to baseline. Matches.
3. `src/vibe/vibe_web.py:3512-3553` - placeholder check runs before the configured check; returns `verify_placeholder` with `VERIFY_<KEY> (.vibe/project.env): <DE sentence>`; `verify_not_configured` remains only for the truly empty case; `do_POST` maps `ok=False` to HTTP 400 (vibe_web.py:1862). Matches.
4. `bin/web/nova-project-verify.js` - inline error uses the core sentence (39), `nvpVerifyGoto(key)` defaults to quick (51-53), placeholder alert `data-nv-verify-placeholder-alert` with `Zum Feld <ENV>` button (349-359), missing alert text unchanged (364) and suppressed for package/full placeholders (360-367), DE/EN entries for both new strings (400-402, 440-442, 471-473), `TODO-Platzhalter` pill unchanged (31, 397, 468). Matches. The ticket's "direct link into the field" is implemented by this button plus the settings alert.
5. Docs - `docs/features/GH-422.md` (new), `docs/features/current/verification.md:59-87` (new section, English), `docs/handbuch.md:350-367`, `docs/features/README.md:151`, and the GH-422 `aenderungen` entry in `docs/import-manifest.json:3-24` are present and consistent with the code.
6. Tests - exactly the six files named in the manifest were changed; method-level comparison with the baseline shows only additions or contract-driven strengthening, none removed.

**Findings**

- **Minor - `docs/features/GH-422.md:55`:** the verification table claims `tests.unit.test_package_gates.PreflightTest` ran with "15 tests OK", but the class (`tests/unit/test_package_gates.py:238-448`) contains 14 test methods (lines 258, 261, 268, 282, 289, 296, 310, 324, 337, 350, 369, 386, 407, 424). Consequently the handoff sum "80 Tests" is 79 by static count (38 verify_scripts + 8 api + 8 i18n + 14 PreflightTest + 11 WebRunApiTest). The other counts check out exactly (54, 11, 6, 60), so this looks like a stale number for one class. Correct the count.
- **Minor - `src/vibe/vibe_verify_scripts.py:259-270` (with `tests/unit/test_verify_scripts.py:258`):** `package_check` now also treats a whitespace-only `VERIFY_PACKAGE` as unset when `VERIFY_FULL` is valid (test expectation flipped `False`→`True`). This goes beyond the literal placeholder contract, but it is consistent with `verify_command()` stripping values (`src/vibe/vibe_cli.py:1033`) and with the new preflight presence rule; it is explained only in a test comment. A sentence in `GH-422.md` would make the behavior change traceable (optional).
- **Nit - `src/vibe/vibe_verify_scripts.py:260`:** the docstring "Warnregel der Abschlussschranke – dieselbe wie in `preflight_errors`" is now only partly true, because the preflight additionally reports `VERIFY_QUICK` and computes presence itself. Optional rewording.

No blockers: no gate or baseline changes (`tests/verify-baseline.json` is identical to the start state in the reviewed range and is not part of the GH-422 manifest entry), no weakened assertions, no secrets or temporary artifacts in the changed files, and i18n coverage for the new UI strings is complete in DE and EN.

**Evidence verification**

- **Test-first red counts:** reconstructed statically against the start-state code and consistent: `test_verify_scripts` = 12 (9 method-level failures plus 3 failing `package_check` sub-cases: `make`+TODO, `" "`+`make`, `todo:check`+TODO); `PreflightTest` = exactly the 7 new placeholder tests (the 5 pre-existing plus the 2 missing-package tests pass on the old code); `test_verify_scripts_api` = 3 (placeholders list, `package_ok`/`placeholders` after save, exact message); `test_i18n_coverage` = 1 (new sentence lookup); `WebRunApiTest` = 4 (package placeholder, full placeholder with valid package, quick placeholder, package-before-full); browser = 2 (the strengthened `assertNotIn("TODO")` in the existing test and the new placeholder-alert test).
- **Green runs / gate run:** not re-runnable in this session - there is no shell, terminal or test-runner tool available to the reviewer. `bash scripts/verify.sh quick` (Exit 0) could therefore not be independently reproduced; the changed code paths and the test expectations were reviewed instead.
- **Manifest:** the GH-422 entry lists exactly the 15 touched files, and the `files` entries for the four program files changed relative to the baseline (`bytes` 15033/93207/202426/25850 vs 14116/92584/201922/24409). SHA-256 values and `python3 scripts/check-import-manifest.py` could not be recomputed without a shell; only the entries were verified to exist and the sizes differ from the start state in the expected direction.
- **Working tree hygiene:** `__pycache__` files under `tests/unit` are covered by `.gitignore`; no generated artifacts appear in the changed-file set.

Verdict: PASS
