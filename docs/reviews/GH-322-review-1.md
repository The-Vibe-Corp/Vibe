# Independent Review — GH-322 (Round 1)

## Summary

Independent read-only review of GH-322 (branch `feature/m0p/gh-322`, start commit `1f9d740`). The change set fixes transient toasts being covered by the right-anchored dynamic sidebars. I reconstructed every listed file against the sibling start-state baseline (`…-baseline`), inspected the working copies, checked the Trilium page via MCP, and evaluated the supplied check output.

Implementation and verification are sound. No Critical, High, or Medium finding remains. The only items are non-blocking suggestions and documented verification limits.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 3 (suggestions only).

## Change set reviewed

| File | Nature (vs. start state) |
|---|---|
| `bin/web/nova.css` | `.nv-toasts` offset/z-index/ clamp rework (base `823`→`828`); new `body[data-nv-context-open="true"]` var (`829`); mobile reset (`949–952`). The `.nv-context-scrim`/`.nv-context` z-index lines (`2045–2046`) are **unchanged** from baseline (`2036–2037`) — only line numbers shifted. |
| `bin/web/nova-widgets.js` | New `nvSyncToastEditViewWidth()` (`602–612`); calls added in `fill` (`634`), `onClose` (`638`), resize `move` (`674`). |
| `tests/browser/test_shell_ui.py` | New class `F34ToastSidebarVisibilityTest` (`1186–1393`) with 3 tests. Existing `F34ToastPeekTest` / `F34ContextPanelTest` byte-for-byte unchanged. |
| `docs/features/current/ui-shell.md` | New English bullet at `63–70`. |
| `docs/import-manifest.json` | New `GH-322` entry `4–10`; file hashes/bytes `3188–3197`. |
| `docs/features/GH-322.md` | New delivery record (`1–71`). |
| `TICKET-GH-322.json` | Working copy still `state: in-progress`, `commit: ""` (`5`, `13`); absent from baseline — **not** staged/committed, as required. |

## Acceptance criteria

1. **Toast visible left of the open context panel on desktop** — **PASS.** `nova.css:828–829` sets `right: calc(max(--nv-toast-context, --nv-toast-editview) + space4)` and `--nv-toast-context: min(92vw, 420px)`; body attribute set at `nova-core-shell.js:774` and removed at `783`. Evidence: `test_shell_ui.py:1263–1303` asserts viewport containment, `toast right ≤ panel left + 1`, and `elementFromPoint` hits the toast; red phase recorded `toast right=1384, panel left=980`.

2. **Toast visible left of the edit view, following real/custom width** — **PASS.** `nova-widgets.js:602–612` publishes `editView.style.width` to `--nv-toast-editview` on `fill` (`634`) and resize drag (`674`), removes on close (`638`). Evidence: `test_shell_ui.py:1307–1357` sets `nv-editview-width=600`, asserts panel width ≈600 and toast right ≤ panel left; red phase recorded `toast right=1384, panel left=800`.

3. **Return to normal top-right position after close** — **PASS.** Test assertions at `1295–1302` and `1349–1356` (gap ≤ 40px); var removal at `nova-widgets.js:638` and body-attribute removal at `nova-core-shell.js:783`.

4. **Both panels open → wider one wins** — **PASS (implementation).** Single `max()` expression at `nova.css:828`; documented at `ui-shell.md:66–68` and `GH-322.md:16–19`. No dedicated test (see Minor suggestion 2).

5. **Mobile fallback: toast stays on top of near-fullscreen drawer** — **PASS.** `nova.css:949–952` locally zeroes both vars and resets `right`/`max-width`. Evidence: `test_shell_ui.py:1361–1393` for both drawers at 390×844; red phase hit `.nv-context-head`/`.nv-editview-body`.

6. **Stacking above scrims/panels** — **PASS.** `nova.css:828` raises toast to `z-index: 70`; scrims/panels are 66/67/68/69 (`nova.css:2045–2050`). Tests use `elementFromPoint`, not just geometry.

7. **Test conventions / no weakening** — **PASS.** New class named by feature (`F34…`), not ticket ID (`test_shell_ui.py:1186`). Existing toast/context assertions unchanged vs. baseline. Test harness uses temp HOME, isolated state, dedicated ports, fake harness (`test_shell_ui.py:648–774`), per AGENTS.md.

8. **Import manifest correctness** — **PASS.** Entry `import-manifest.json:4–10` lists both changed program files with a German rationale; hashes/bytes at `3188–3197`. `VERIFY_QUICK` (`.vibe/project.env:2`) runs `check-import-manifest.py`, so the supplied `quick` exit 0 validates byte counts and SHA-256. I could not independently recompute the digests (shell denied — see limits).

9. **Living feature docs + delivery record + Trilium** — **PASS.** `ui-shell.md:63–70` (English, feature-organized); `GH-322.md` contains ticket/title, what changed, verification (including the full-run outcome `53–66`), and links `68–71`. Trilium page `ntiocZzF5kod` under Features exists, is German, describes realized scope, changes, and a manual how-to.

## Required fixes

None.

## Verification limits

- Direct `shell` is denied in this review session and no Git tool exists in the catalog. I could not run `git status`/`git diff`; the change set was taken from the supplied list and each file was compared manually against the sibling `<worktree>-baseline` copy. Untracked files outside that list cannot be ruled out.
- SHA-256/byte values were not recomputed from raw bytes; correctness rests on the supplied `verify.sh quick` exit 0 (which does invoke `check-import-manifest.py`) rather than my own hash calculation.
- `bash scripts/verify.sh full` did **not** reach green or `BASELINE-OK`: exit 7, `tests=3971 failed_modules=4`. Three modules are committed baseline entries (`test_bazzite_starter`, `test_private_server`, `test_sandbox`; `tests/verify-baseline.json:13,18,37`). The fourth, `test_output_view_api`, is not baselined; the only failure is `SubagentLivenessProjectionTest.test_child_on_second_session_page_is_found`, with focused single-test runs OK twice and the module 80/80 OK. The triage is credible: the change touches only frontend CSS/JS/docs/tests, and this is the same flake signature recorded for GH-320 (`GH-320.md:61–69`), where review reached PASS once the outcome was documented (`GH-320.md:76–79`). `GH-322.md:53–66` records it explicitly. I therefore treat this as a documented verification limit, not a blocking defect; no rerun or baseline change was made.

## Optional non-blocking suggestions (Minor)

1. `docs/features/F34.md:14–17` still says the peek area "sitzt optisch direkt unter der Glocke oben rechts" with no mention of the GH-322 exception. A one-line cross-reference to `ui-shell.md` would keep the German design-decision record consistent.
2. No dedicated browser case for "both panels open → wider wins" or for the resize-drag sync at `nova-widgets.js:674`. Both are one-line implementations of already-tested patterns, so this is coverage polish, not a required new test.
3. The mobile zeroing breakpoint is `639px` (`nova.css:912,949–952`) while the edit view becomes full-screen already at `768px` (`nova.css:2189`). At 640–768px with the edit view open the toast is unnecessarily offset/narrowed, though it remains visible on top via `z-index: 70`. Aligning the reset to `768px` would avoid the cosmetic gap.

Verdict: PASS
