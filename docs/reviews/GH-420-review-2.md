# Independent Review — GH-420 (round 2)

Reviewer: independent code reviewer (read-only)
Scope: `vibe-GH-420-1m4t9koy` (branch `feature/m0p/gh-420`, start commit `e47f088`), focused re-review of the round-1 findings against the sibling start-state copy `vibe-GH-420-1m4t9koy-baseline`.
Method: read-only file inspection. No shell/git tool is available in this subagent session, so tests and `scripts/check-import-manifest.py` could not be executed (see *Verification and limitations*).

## Summary

The round-1 Medium blocker is fully resolved: both check surfaces are now coloured by `data-result` for all three states, through selectors that apply to every provider-badge location, without colliding with the existing green "Verbunden" badges. The manifest byte count for `bin/web/nova.css` matches the actual change exactly, and the round-2 browser test is a meaningful colour regression test. I found no new blocking issue; only a few stale documentation counts remain.

Finding counts: **Critical 0 · High 0 · Medium 0 · Minor 3 (non-blocking)**

## Findings

### Round-1 blocker (Medium): resolved

- **Positive evidence (`bin/web/nova.css:3008-3020`):** the new block defines `ok` → `var(--nv-ok-text)`, `failed` → `var(--nv-error-text)`, `unchecked` → `var(--nv-muted)` for both `.nv-opencode-provider-check[data-result=…]` and `.nv-opencode-model-check-status[data-result=…]`. All three states are covered on both surfaces.
- **Provider badge (`bin/web/nova-setup.js:1702-1704`):** the element carries `nv-opencode-provider-badge nv-opencode-provider-check` plus `data-result: state`, where `state` is only `ok|failed|unchecked` (`:1688-1695`). The same factory is used at all three locations named in round 1: explorer `:2041`, provider card `:2106`, setup header `:2186`.
- **Model status (`bin/web/nova-setup.js:2331-2333`):** the span carries `nv-opencode-model-check-status` and `data-result` with the same three values (`:2321-2330`).
- **No collateral damage:** the other `.nv-opencode-provider-badge` users (`bin/web/nova-setup.js:2039`, `:2104`, `:2179-2183`) do not receive the check class and keep the base green rule for "Verbunden"/"Über OpenCode angemeldet". Specificity is sound: the attribute rules (0,2,0) override the base rule `.nv-opencode-provider-badge` (0,1,0) at `bin/web/nova.css:3002-3007`; a repository-wide grep finds no other rule for either class. Dark mode is inherited through the tokens (`bin/web/nova.css:221`, `:243`, `:247`).

### Minor observations (non-blocking)

1. **Stale case count in the feature doc** (`docs/features/GH-420.md:87-89`): the acceptance section still says "the seven `ProviderModelCheckUITest` cases", while the verification section (`:105-108`) correctly records `Ran 8 tests … OK`.
2. **Stale test counts in known issues** (`docs/known-issues.md:132-137`): "57 tests" for the full module and "11 tests" for the two GH-420 classes reflect the round-1 run; with the new case it is 58 and 12 (`docs/features/GH-420.md:105-108` records the combined 12-test run).
3. **Forward reference** (`docs/features/GH-420.md:116`): the doc links `docs/reviews/GH-420-review-2.md`, which does not exist until the orchestrator saves this report; the GH-420 manifest entry (`docs/import-manifest.json:4-20`) lists only review 1. Expected workflow, noted for completeness.

## What was checked

1. **Blocker completeness:** all three `data-result` states, both surfaces, and all three badge locations (evidence above). The base green rule remains only for the semantically positive "connected" badges.
2. **Manifest and docs:**
   - The GH-420 entry (`docs/import-manifest.json:4-20`) lists `bin/web/nova.css`, the JS/source/tests/docs files, and describes the round-2 colour fix and the nova.css hash update.
   - The nova.css file entry (`docs/import-manifest.json:3852-3856`) records `bytes: 145398`, `sha256: c00f…`; the baseline entry (`…-baseline/docs/import-manifest.json:3833-3837`) records `144907` / `12f0…`.
   - I verified the byte delta independently: the only nova.css change since the baseline is the 13-line block (markers shift by exactly +13 both before and after it: `.nv-opencode-provider-empty` 3008→3021, `.nv-result-mark.is-ok` 3816→3829). The block measures exactly **491 UTF-8 bytes** (computed in the Code Mode runtime), and `144907 + 491 = 145398` matches the manifest. The SHA-256 value itself could not be recomputed without shell access.
   - `docs/features/GH-420.md` matches the claims: colour flow sentence `:63-66`, verification numbers `:95-116`, review references `:113-116`.
3. **Test diff:** the round-2 addition is `test_check_badges_are_not_rendered_in_ok_green` (`tests/browser/test_setup_ui.py:3810-3877`) with the probe helpers `:3797-3808`. It compares computed colours of the rendered badge/status against probe elements using the same tokens, for `unchecked`, `failed` and `ok`; it would fail without the fix (negative states were green, model status unstyled) and it keeps the existing text/`data-result` contracts. No existing GH-420 expectation was removed or relaxed in the current file (the class contains the seven prior cases plus this one). One style nit: the anti-green assertion at `:3855-3858` degenerates to `green != None` for the `ok` scenario because of the conditional expression; harmless, since `ok` is positively pinned to green at `:3851-3854`. I could not isolate the exact round-2 diff (no round-1 snapshot or git diff available).
4. **Accepted minors:** `docs/features/GH-420.md:126-131` correctly records the stale-check-record limitation (explicit provider record wins over a newer key check after a key change), matching round-1 minor 1. The other two minors remain unfixed as accepted.

## Verification and limitations

- No shell tool exists in this subagent session, so I could not run the test suites or `python3 scripts/check-import-manifest.py`; the reported test results are supplied evidence, not independently reproduced. Manifest structure, entries and byte counts were verified statically as described above; the SHA-256 value is unverified.
- No files were modified, added, or committed by this review.

Verdict: PASS
