# Review report B4 (round 5) — focused re-review of the round-4 follow-ups

**Package:** B4 · **Branch:** `feature/m0p/b4` · **Worktree:** `/home/vibe/vibe-workspace/_logs/worktrees/vibe-B4-vhkfrwaf` (uncommitted, whole package in the working tree)
**Method:** read-only again; no shell/git tool in this session, so nothing was rerun. I verified the follow-ups against the round-4 state, the baseline copy, and the ticket/AGENTS rules by reading the files.

**Summary:** Critical 0 · High 0 · Medium 0 · Minor 4. All round-4 Minors addressed in this round (1, 2, 6 and the code part of 3) are actually closed; the strengthened tests are stronger, no existing expectation was weakened, and no new false-success or error-rendering path was introduced.

## Findings

### Critical
None.

### High
None.

### Medium
None.

### Minor

1. **Delivery record still contains round-4 statements that the round-5 code no longer matches.** `docs/features/B4-install-erfolg-trotz-fehler.md:32-35` still says "`already` and `code == 0` stay a `_success` answer"; after the fix `already` with a non-zero code raises (`src/vibe/vibe_setup_opencode.py:978-989`). Line `:145-146` still says the original is "truncated to the existing `OUTPUT_LIMIT` (4000 characters)" although the effective cap is the harness `_short` at 200 (correctly described at `:44-45`). The Verification section (`:115-124`) still reports the round-4 counts (69 OK / test_harness 72 OK) instead of the round-5 145 OK, and the pointer at `:12` names `B4-review-4.md`. Documentation polish only; the behavior is correct.

2. **The manifest's B4 `aenderungen` list omits a changed file.** `docs/import-manifest.json:5-22` lists the docs added in this round but not `tests/unit/test_harness.py`, which gained `test_10_user_local_install_uses_the_expanded_home_prefix` (`tests/unit/test_harness.py:576-612`). The hash-checked `files` section is unaffected (tests are outside scopes), so this is bookkeeping only.

3. **The `INSTALL_PATH_RE` unanchoring is correct by reading but not pinned by a test.** `src/vibe/vibe_setup_opencode.py:66` (`(?i)npm error\s+path\s+(\S+)`) fixes the single-line harness output, but no case would fail with the old anchor: the unit case uses multi-line output where `^npm error path` also matched (`tests/unit/test_setup_opencode.py:551-558`), and the API case still succeeds through the `/usr/local` fallback (`src/vibe/vibe_setup_opencode.py:942`, `tests/unit/test_setup_opencode_api.py:493-529`). A unit case with whitespace-collapsed output and a non-`/usr/local` path would pin it.

4. **Cosmetic notes from the janitor pass.** F8 removes the inner `.nv-opencode-feedback` wrapper for non-install errors (the alert becomes a direct child of the outer live wrapper, `bin/web/nova-setup.js:1638-1645`); no CSS or test depends on the nested node (`bin/web/nova.css:3177`). Also, `_run_install` with `code == 0` and a truthy non-boolean `already` would still say "bereits installiert" (`vibe_setup_opencode.py:978-983`); the harness only returns a bool.

## Focus answers

**(a) Do the fixes close Minors 1, 2, 6 and the code part of 3 without new false-success/error paths?**
- Minor 1: yes. `code == 0` is now the only success gate; `already` only chooses the message (`vibe_setup_opencode.py:978-989`). `vibe_harness.install` still couples `already` with `code: 0` (`vibe_harness.py:278-294`), and `test_install_with_already_but_nonzero_exit_is_a_failure` covers both `install` and `install_local` plus the real-already success case (`test_setup_opencode.py:602-644`).
- Minor 2: yes. `output or message` guarantees a non-empty `output` on failure (`vibe_setup_opencode.py:989`); the web layer is unchanged (`vibe_web.py:2657`). Unit cases cover `""` and whitespace (`test_setup_opencode.py:646-675`), and the API case uses a silent npm mode (`test_setup_opencode_api.py:69-79, 531-559`).
- Minor 6: yes. `installLocalConsentOpen = false` is reset with the other drafts (`bin/web/nova-setup.js:4442-4443`).
- Minor 3 (code): yes. The unanchored regex matches collapsed output; `/usr/local` fallback intact (`vibe_setup_opencode.py:66-67, 940-943`). Residual test gap: Minor 3 above.
- No new false-success path: `code != 0` always raises, `already` cannot bypass it, and the frontend still only renders success feedback when `openCodePost` returns an answer (`nova-setup.js:2545-2557, 2582-2601`). No new error-rendering path: F8's kind change only alters the `data-nv-opencode-original` value (no CSS/test depends on it) and the wrapper removal is visually neutral.

**(b) Are the strengthened tests genuinely stronger and not weakened anywhere?**
- Yes. `test_install_local_conveys_the_user_prefix_and_succeeds` now patches `vibe_harness.install` and asserts the exact `str(home / ".local")` prefix passed through the real `install_local` (`test_setup_opencode.py:677-718`); an unexpanded `~/.local` or any other `.local` path fails.
- The API test asserts the exact expanded prefix from the npm argv log (`test_setup_opencode_api.py:582-589`), and the new harness case asserts the exact argv `npm install -g @opencode/cli --prefix $HOME/.local` (`test_harness.py:576-612`).
- No weakened/deleted expectations: method inventories are baseline ∪ {new cases} (56 = 54+2, 16 = 15+1, harness 72+1), all previous names remain, and the only rewritten assertions are the two prefix checks, which became stricter.

**(c) Do the doc corrections match the tree?**
- Requested corrections are accurate: `docs/features/README.md:249` now attributes the appended section to the third B4 only; `docs/features/B4.md:216-218` now assigns rounds 1–2 to the Pi-harness B4 and round 3 to `B4-install-leerer-laufzustand`; `docs/features/current/ui-shell.md:63-64` says "redacted and truncated". `docs/handbuch.md:144,155`, `docs/OPENCODE.md:13`, `docs/INSTALLATION.md:89` and `docs/baseline.md:265` mention the user-local variant / `install_local`.
- Residual stale statements: Minor 1 above.

**(d) Any NEW Critical/High/Medium?**
No. The changed production code is small and fail-closed; the new tests are additive and stricter; the docs corrections are accurate except for the leftovers in Minor 1.

## Acceptance criteria (unchanged, still met)

| AK | Result | Evidence |
| --- | --- | --- |
| Exit ≠ 0 → no "Installation completed." and no green step | Met | `vibe_setup_opencode.py:978-989`; `vibe_web.py:1634-1645, 2650-2658`; `nova-setup.js:2545-2557`; browser test `tests/browser/test_setup_ui.py:2535-2539` |
| "Original message" non-empty | Met | `output or message` fallback (`vibe_setup_opencode.py:989`); unit/API cases above; browser original assertion `test_setup_ui.py:2544-2551` |
| Local variant installs and turns the step green | Met when `~/.local/bin` is on PATH (documented limitation, `B4-install-erfolg-trotz-fehler.md:140-144`) | Fixed prefix `vibe_harness.py:297-312`; exact argv tests above; browser `test_setup_ui.py:2553-2574` |

## Verification-evidence check

- **Counts are internally consistent.** `145 = 56 (test_setup_opencode) + 16 (test_setup_opencode_api) + 73 (test_harness: 69 defined methods + 4 inherited by `OpencodeRegressionTest` from `PiStreamFormTest`).` Browser remains 40 (7 base + 17 + 10 + 5 + 1, with inherited cases disabled in the specialised classes). The claimed red phase of 5 subTest failures matches exactly the new cases: 2 (already+nonzero subtests) + 2 (empty/whitespace output) + 1 (API silent npm).
- **No existing test was removed or renamed** in all three files (inventory comparison).
- **`quick`/`package`:** in this worktree `package` runs `quick` plus `VERIFY_PACKAGE_TESTS` (`scripts/verify_engine.py:718-722`), and `.vibe/project.env` has no `VERIFY_PACKAGE_TESTS`, so the reported exit 0 for both covers the static checks (including manifest bytes/SHA-256 via `scripts/check-import-manifest.py:116-137`) but is not additional test evidence. The four `files` entries are visibly refreshed (e.g. `bin/web/nova-setup.js` 253387 bytes at `docs/import-manifest.json:3411-3414`); I could not recompute the hashes in this read-only session.
- **Full run:** the 4073-test run predates these fixes; its only package-caused module was the ruff formatting finding, now fixed. The follow-ups touch four program files, and the focused suites plus browser suite, `test_core_cleanup` and `ruff` cover them; per AGENTS.md no second full run is justified for these narrow changes. I did not rerun anything, so green/red claims rest on the supplied evidence.

## Scope

Every change in this round maps to a round-4 Minor or the janitor list: exit-code ordering, output fallback, path regex, `selectStep` reset, user docs, docstrings/comment, `_require_install_access` dedup, `if error.output`, and the F8 feedback kind/wrapper. No unrelated change, no dead code, no speculative abstraction.

Verdict: PASS
