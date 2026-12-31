# Independent review report — GH-369, round 3 (test isolation after the dev merge)

## Scope and method

- Reviewed commit `d070630` ("GH-369: Test-Isolation nach Merge: HOME statt nur PATH in der stale-Vorbedingung") on `feature/m0p/b6` in `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-B6-1m69_d10`.
- No shell/git tool is available in this session, so I could not run `git show d070630`, `git diff 0514600..d070630`, or `python3 -m unittest tests.unit.test_setup_systemcheck` (the run was allowed by the assignment but is not executable here). I verified read-only instead: the HEAD commit message (`COMMIT_EDITMSG` in the worktree gitdir), the commit chain in its `logs/HEAD` (`ed244ec → c00993a → 0514600` merge `→ d070630`), and the resulting file states in the worktree. Nothing was modified.
- The exact per-commit diff could therefore not be reproduced; the assessment is of the post-commit state of the two named files plus the commit identity above.

## The change

1. `tests/unit/test_setup_systemcheck.py:943` (one line): the stale-process precondition now runs under `mock.patch.dict(os.environ, {"PATH": str(sysbin), "HOME": str(home)})` instead of patching only `PATH`.
2. `docs/features/GH-369.md:107-113`: a new paragraph in Verification recording the cause (the `origin/dev` merge brought B3's `vibe_harness.binary_path()` with its `$HOME/.local/bin` fallback), the fix (isolate `HOME` as well) and the green module run.

## Assessment

**Correct and minimal isolation.** `doctor_entries()` resolves the harness binary through `vibe_harness.binary_path()` (`src/vibe/vibe_cli.py:2283`), and `binary_path()` falls back to `<HOME>/.local/bin/<binary>` when `PATH` has no hit (`src/vibe/vibe_harness.py:214-231`). On this machine `/home/nutzer/.local/bin/opencode` actually exists (verified by reading it; it is reported as a binary), so with the real `HOME` the fixture's mocked `probe` ("ready") plus a resolvable binary made the harness entry `ok=True`, violating the precondition assertion at `tests/unit/test_setup_systemcheck.py:949-950`. The patched `HOME` is `case/home`, created empty except for `.profile` (`tests/unit/test_setup_systemcheck.py:929-937`), so it has no `.local/bin` and the fallback cannot hit. That is the smallest change that removes the host dependency, and it matches the pattern already used in this module (`tests/unit/test_setup_systemcheck.py:330-331, 389-390`).

**The test keeps its claim.** Stale view: `PATH` without the fake tool dir and `HOME` without `.local/bin` → harness entry not ok (`:943-950`). Fresh login shell: `~/.profile` prepends `fakebin` → `fresh` true, harness ok and `params.path` contains `fakebin` (`:952-959`). The HOME isolation is in fact part of the scenario's premise ("installed after process start"), not merely hygiene, because `binary_path()` reads `HOME` at call time.

**Product behaviour.** The commit changes no `src/` or `bin/` file; it is test and documentation only. The doc's "Product behaviour is unchanged" is correct.

**Documentation.** The paragraph is accurate: `docs/features/B3.md:188-193` documents `binary_path` as B3's change, and the package baseline copy (`…-baseline/src/vibe/vibe_harness.py`) has no `binary_path`, so "brought" is right. The `Ran 39 ... OK` figure matches the 39 test methods in the module. It is proportional: six lines in the existing Verification list, no restructuring, no other ticket's evidence touched. No manifest hash refresh is needed: `docs/import-manifest.json` already lists both files in the GH-369 entry (`:13, :17`), and the hashed `files` section covers program files only.

## Suggestions (non-blocking)

1. The precondition message at `tests/unit/test_setup_systemcheck.py:946` still says only "opencode im stale-PATH sichtbar"; since the premise now also depends on `HOME`, naming both would shorten future diagnosis.
2. Optionally assert `vibe_harness.binary_path("opencode")` is empty inside the patched block to document the HOME dependency directly; the `parent["ok"]` assertion already covers it indirectly.
3. The Verification section now records "28" (`docs/features/GH-369.md:79`) and "39" (`:113`) for the same module at different times; a half-sentence noting the dev-merge additions would prevent the apparent contradiction.

## Evidence assessment

- The recorded green run could not be reproduced here (no shell in this session). Statically, the change is a pure isolation of an environment dependency, 39 test methods exist, and no other code path of the test depends on the real `HOME` (`doctor_entries()` uses it only for the harmless `disk_home` entry, `src/vibe/vibe_cli.py:2432-2448`).
- I could not produce the exact `git show` diff to independently confirm that the commit contains exactly these two files; the commit identity and the two files' final state are verified, and the test change is exactly the one line quoted above.

## Verdict

The one-line HOME isolation is correct, minimal and preserves the test's intent; product behaviour is untouched and the documentation is accurate and proportionate. Only optional nits remain.

Verdict: PASS
