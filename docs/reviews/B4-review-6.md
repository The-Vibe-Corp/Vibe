# Review report B4 (round 6) — merge integration of origin/dev (B3 + B15)

**Package:** B4 · **Branch:** `feature/m0p/b4` · **Worktree:** `vibe-B4-vhkfrwaf`
**Reviewed state:** HEAD `52ae162` ("B4: Home-Pfade in den Review-Reports anonymisieren") on top of merge `cba144b` ("B4: Merge origin/dev in den Paketbranch (Konflikte mit B3/B15 verschmolzen)") on top of `5096657` (B4 stand). The chain is confirmed by `.git/worktrees/vibe-B4-vhkfrwaf/logs/HEAD:3-6`.
**Method:** read-only. This session has no shell/git tool, so I could not run `git show`/`git diff` or any test. I read the tree, the git reflog, the baseline copy (`../vibe-B4-vhkfrwaf-baseline`, pre-B3) and the dev checkout at `~/projects/vibe` (contains B3 and B15, no B4) and compared the files by reading them.

**Summary:** Critical 0 · High 0 · Medium 0 · Minor 3. Both sides survive the resolution. The merged test inventories are exact unions of the two sides (`dev ∪ B4 additions`), so no test case was removed. The manifest keeps the B4 and the B3 work-package record. Three Minor issues remain: two stale statements in the B4 delivery record and one API test whose discriminating power was lost through the merged default-install composition.

## Findings

### Critical
None.

### High
None.

### Medium
None.

### Minor

1. **The B4 delivery record still names the old parameter `prefix`.** `docs/features/B4-install-erfolg-trotz-fehler.md:54` says "`setup_plan()`/`install()` gained an optional `prefix` appended as `--prefix <dir>`", but the integrated API is `npm_prefix` (`src/vibe/vibe_harness.py:305`, `:332`; call sites `src/vibe/vibe_setup_opencode.py:403`, `:760`). A maintainer following the record will look for a keyword that no longer exists. (Line `:26` also shows `--prefix ~/.local` as shorthand; the actual argv uses the expanded path, `vibe_harness.py:377`, as `:53` correctly says.)
2. **The documented PATH limitation is obsolete after the merge.** `docs/features/B4-install-erfolg-trotz-fehler.md:159-163` states that "the probe resolves only what PATH sees", so a successful local install can stay red and give no hint. B3's `probe()`/`binary_path()` now resolve `<HOME>/.local/bin` even without a PATH entry (`src/vibe/vibe_harness.py:214-231`, `:246-257`), which is exactly what B3 documents (`docs/features/B3.md:173-176`, `docs/known-issues.md:121`). In the merged code the installed indicator turns green (HOME set); only agent runs/CLI still depend on PATH. The text contradicts the merged behavior.
3. **One API test no longer proves what its docstring claims.** `tests/unit/test_setup_opencode_api.py:467-491` (`test_fake_npm_install_moves_the_following_get_to_state_d`) the fake npm installs the fake binary on *every* successful invocation (`test_setup_opencode_api.py:67-100`, env `:162-163`). After the merge, `_install_default` first probes `npm config get prefix` (`src/vibe/vibe_setup_opencode.py:402-403`), so the probe itself creates `opencode`; `vibe_harness.install` then returns `already=True` (`src/vibe/vibe_harness.py:344-351`) and `npm install` never runs. The test still passes and checks the A→D state, but it no longer distinguishes a working install command from the prefix-probe side effect. Suggested tester fix: let the fake npm answer `config get prefix` without installing (e.g. print a writable temp path) or assert the `npm install` line in `npm.argv.log`.

## Integration decisions

| # | Decision | Result | Evidence |
|---|---|---|---|
| 1 | Unified `npm_prefix`; `install_local` calls `install(..., npm_prefix=expanduser(LOCAL_PREFIX))` | Met | `src/vibe/vibe_harness.py:305`, `:332`, `:363-378` |
| 2 | `_resolve_deps` keeps both: `npm_prefix` + `_install_default` closure and `install_local` | Met | `src/vibe/vibe_setup_opencode.py:400-406` |
| 3 | Exit code wins; prepend only on `code == 0 and not already` with detected prefix | Met | `src/vibe/vibe_setup_opencode.py:1000-1026` (prepend `:1007-1013`, success gate `:1014`, failure `:1020-1025`) |
| 4 | Single `_action_install`; `_require_install_access`, `_action_install_local`, `_ACTIONS["install_local"]` kept | Met | `vibe_setup_opencode.py:994-997`, `:1029-1031`, `:1034-1037`, `:1256-1265` |
| 5 | Docs merged; B4 and B3 manifest entries kept, hashes/bytes refreshed | Met with finding 1/2 | Manifest entries `docs/import-manifest.json:4` (B4) and `:28` (B3); one `files` entry each for `src/vibe/vibe_harness.py:3591` and `src/vibe/vibe_setup_opencode.py:3701`. I cannot recompute bytes/SHA-256 without a shell; the supplied `quick`/`package` exit 0 (137 files) covers the manifest check |
| 6 | Authorized test changes (a), (b), (c); no test removed | Met (caveat finding 3) | (a) `tests/unit/test_setup_opencode.py:902-975` (failure sub-case expects `install_failed`, PATH guard kept at `:957`); (b) `tests/unit/test_setup_opencode_api.py:582-597` (searches all npm log lines); (c) `tests/unit/test_setup_opencode.py:821-826` (`npm_prefix` + `strings()` fallback), also `:1011-1013` |

## Test inventories (no reduction)

- `tests/unit/test_setup_opencode.py`: dev 59 → merged 65 = dev ∪ 6 B4 cases (`test_install_with_nonzero_exit_fails_with_cause_and_original_output`, `test_install_failure_in_single_line_output_names_the_target_path`, `test_install_with_already_but_nonzero_exit_is_a_failure`, `test_failed_install_with_empty_output_still_carries_a_message`, `test_install_local_conveys_the_user_prefix_and_succeeds`, `test_install_local_without_consent_does_not_run_the_installer`). All 59 dev names are still present.
- `tests/unit/test_harness.py`: dev 82 defined → merged 83 (only `test_10_user_local_install_uses_the_expanded_home_prefix` added); 4 inherited → 87, matching the supplied gate.
- `tests/unit/test_setup_opencode_api.py`: dev 13 → merged 16 (+3 B4 cases), matching the supplied gate.
- `tests/browser/test_setup_ui.py`: merged classes = dev classes + `FailedInstallUITest`; every class after `SetupUIBase` is shifted by the same +77 lines (e.g. `OpencodeStepUITest` 873 lines, `VaultBootstrapUITest` 178 lines in both), so no existing case was dropped.
- `test_setup_vibe.py`, `test_setup_systemcheck.py`, `test_opencode_adapter.py`, `test_sandbox.py`: identical to dev at every checked anchor (same line numbers).

## Merge hygiene and side-by-side check

- No conflict markers anywhere in the tree (`^<<<<<<<`, `^=======$`, `^>>>>>>>`, `^|||||||` grep: no matches), no `*.orig`/`*.rej`/`*~` files.
- No duplicate definitions: `vibe_setup_opencode.py` has one `_action_install`, `_action_install_local`, `_run_install`, `_require_install_access`, `_install_failure_message`, `_prepend_user_bin`; `vibe_harness.py` has one `install`, `install_local`, `LOCAL_PREFIX`. No stale `prefix=` call site remains in the install code (only historical review prose at `docs/reviews/B4-review-4.md:29,52,72`).
- `src/vibe/vibe_harness.py`: exactly dev + 23 lines (docstring lines for `npm_prefix` in `setup_plan`/`install`, `LOCAL_PREFIX`, `install_local`); `user_local_prefix`/`user_npm_prefix`/`binary_path`/`probe` are textually identical to dev.
- `src/vibe/vibe_setup_opencode.py`: dev + B4 additions (`SetupOpenCodeError.output` +1, `INSTALL_*` constants +5, module docstring +1, `install_local` dep +1, the B4 helper block). B3's `_action_install` was replaced by the 3-line dispatcher; `_install_view` and `_prepend_user_bin` are identical to dev.
- `src/vibe/vibe_web.py`: dev + exactly 7 lines (`_error(extra)` incl. docstring, and the `output` field in `_post_setup_opencode`); all later anchors shift by exactly +7.
- `scripts/setup-vibe.py` and `src/vibe/vibe_cli.py`: unchanged relative to dev at all checked anchors.
- Docs preserve both sides: `docs/OPENCODE.md:13-32`, `docs/INSTALLATION.md:89`, `docs/handbuch.md:144,155`, `docs/features/current/install-release.md:38-45`, `README.md:89`, `docs/known-issues.md:111-133`, `docs/features/README.md:177,178,221,251-253`.
- `52ae162`: `docs/reviews/B4-review-4.md` and `B4-review-5.md` contain no `/home/<name>/` or `/Users/<name>/` paths (grep); only the generic worktree name remains (`B4-review-5.md:3`). Both verdict lines are unchanged (`B4-review-4.md:74`, `B4-review-5.md:69`: `Verdict: PASS`).

## Notes (residual risks, not merge errors)

- `_run_install` prepends the *detected global* prefix after a local install (`vibe_setup_opencode.py:1007-1013`), following decision 3. If the global prefix is writable, `install_local` therefore does not prepend `~/.local/bin`, although the binary lands there; the probe still finds it through HOME. Covered by the existing process-local PATH limitation in `docs/known-issues.md:111-133`.
- `install_local` expands `~` through `os.environ`, not its `environ` argument (`vibe_harness.py:366-378`), as prescribed by decision 1; tests patch `os.environ` to compensate (`tests/unit/test_harness.py:800`).

## Verification evidence

I did not rerun anything. The supplied results (quick/package exit 0 with 137 manifest files; focused suites 87/65/16 OK; browser `FailedInstallUITest` OK; `test_core_cleanup` OK; `test_repository_hygiene`/`test_release` 25 OK after the path fix; authorized full run 4121 tests, 120/123 with the baseline `test_bazzite_starter` and the now-fixed home-path modules) are consistent with what I read. The two source-file hashes/bytes and a fresh `git status` could not be checked in this session.

Verdict: PASS
