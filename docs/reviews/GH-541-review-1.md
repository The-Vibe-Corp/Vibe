## Review — GH-541 (round 1)

**Scope and change set reviewed:** working tree against starting commit `f4403b2` on branch `feature/m0p/gh-541`. The `shell` tool was permission-denied in this review session, so `git status --short --untracked-files=all` and `git diff` could not be executed directly; instead the complete change set was reconstructed by recursive file listing and line-by-line comparison against the supplied unchanged scratch baseline at `vibe-GH-541-nq1_he96-baseline`. That comparison found exactly the seven supplied package files (six modified, one new) plus runner-owned `AGENTS.md` and `TICKET-GH-541.json`:

- `bin/web/nova.css` (+25 lines at `:2777-2801`)
- `tests/browser/test_work_ui.py` (+313 lines, new `AssistantLauncherOverlapTest` at `:1002-1312`)
- `docs/features/GH-541.md` (new, read in full)
- `docs/features/README.md:289`, `docs/features/current/support-chat.md:28-36,187-188`, `docs/known-issues.md:89-92`, `docs/import-manifest.json:3-16,5084,5086`

Production JS (`nova-chat.js`, `nova-core-shell.js`, `nova-project-actions.js`) and `tests/verify-baseline.json` are untouched; no test or gate was weakened. Review is read-only; no tests were re-run by this reviewer.

### Acceptance assessment

- **AC1 — 1440×1000, all chat states (closed/open/min), delete button uncovered and centre click opens the confirm dialog: PASS (supplied evidence, independently reasoned against CSS/JS).** `body[data-nv-context-open="true"]` is set by `NV.sidebar.attach` (`nova-core-shell.js:997`) and defines `--nv-toast-context: min(92vw, 420px)` (`nova.css:844`), exactly matching `.nv-context` width (`nova.css:1828-1833`). The new rules at `nova.css:2782-2790` shift `.nv-chat` right by `calc(var(--nv-toast-context) + var(--nv-space-4))`, placing the closed/min launcher and the 420 px open window chat immediately left of the 420 px context panel with a 16 px gap; `.nv-chat` remains z-index 70 above the scrim (68). At 1440 px the open chat occupies x≈24–444 while the panel starts at x=1020, so no overlap is possible. Supplied red run failed on pre-fix CSS with `elementFromPoint` hitting `.nv-chat-launcher` (closed/min) and `.nv-chat-input` (open); supplied green run has `AssistantLauncherOverlapTest` 4 tests OK, including `page.mouse.click(centerX, centerY)` opening a `confirm` dialog naming `AP-101`.
- **AC2 — narrower widths (1280 px / mobile breakpoint) keep delete fully visible and clickable: PASS (supplied evidence + CSS reasoning).** The same shift applies at 1280×800. Below 880 px, `nova.css:2792-2796` lowers the open window chat to z-index 68 (below `.nv-context` 69, above `.nv-editview` 67), and below 600 px `nova.css:2797-2800` adds `padding-bottom: calc(var(--nv-space-4) + 3.5rem)` to `.nv-context`, lifting the scrollable body/actions clear of the unshifted launcher (bottom 16 px + 40 px launcher; 8 px + 40 px below 520 px). At 880 px the shifted 420 px chat fits with 24 px left margin (`880 − 436 − 420 = 24`), making 880 px a sound conservative breakpoint. Supplied coverage: 1280×800 and 375×800 in all three chat states (4 tests OK), plus ad hoc 768×800, 599×800, 880×800 checks (3 OK).
- **AC3 — no new overlap of other bottom panel controls; assistant remains functionally reachable: PASS with noted limitation.** The launcher is moved outside the context panel rather than hidden, and `.nv-toasts` (z-index 70) sits at the top with the same context offset, so no bottom panel control is newly covered. `test_launcher_opens_chat_after_detail_panel_is_closed` verifies the launcher still opens the chat once the panel closes; five existing `ChatUiTest` layout cases (GH-282 side/full toggles), `DeleteTest`, `EditTest`, and chat-over-edit-view checks are supplied green. GH-280/GH-282 preservation is also supported by the `:not([data-nv-chat-side="left"])` guards, the `[data-nv-chat-size="window"]` qualifiers, and full-screen `inset: 0` / `z-index: 70` remaining unaffected.
- **AC4 — browser test uses `elementFromPoint`/click on button centre: PASS.** `_delete_geometry` (`test_work_ui.py:1143-1173`) checks `getBoundingClientRect()` fully inside the viewport, `document.elementFromPoint(centerX, centerY)` resolving to the delete button (`hitIsDelete`) and not inside `.nv-chat` (`hitInChat`); `_assert_delete_centre_clickable_and_click` (`:1190-1237`) performs `page.mouse.click(centerX, centerY)`, asserts a `confirm` dialog containing `AP-101`, dismisses it, and verifies the fixture entry survives. `_stable_delete_geometry` polls for layout stability; the German-language fixture deliberately reproduces the reported geometry; `tearDown` removes the temporary agent, profile, and chat sessions so other `AP22WorkBrowserTest` classes stay isolated.

### Full-gate and verification assessment

Supplied: `check-syntax.py` (239 Python, 8 Bash, 14 JSON), `check-import-manifest.py` (143 files), `check-no-secrets.py`, `verify.sh quick` (exit 0), and `verify.sh package` (exit 0) all pass. `verify.sh full` (no flags) exited 7 with 4770 tests, 125/126 modules passed; the sole failure was `tests.unit.test_setup` (`SetupApiTest.test_post_project_guide_saved_skipped_and_retracked`, `TimeoutError`, module signature `sha256:0d74a32d…`), matching the GH-510 load-dependent flake already documented in `docs/known-issues.md:75-93`. Isolation of that single test passed on both the final worktree (3.658 s) and the unchanged baseline (4.203 s); no GH-541 change touches that module, no baseline entry was added, and the flake is recorded once rather than duplicated. This is consistent with the project's treatment of the same signature in GH-510 and GH-517 (`docs/reviews/GH-510-review-1.md:11`, `GH-517-review-1.md:24-27`): the full gate is neither green nor `BASELINE-OK`, so a **material evidence gap** remains for the release gate (no full parallel run on the unchanged baseline reproduced the signature), but it is not a blocker for this CSS-only package.

Trilium: optional per `AGENTS.md` and not required by this installation/run; repository documentation is complete.

### Documentation and manifest

`docs/features/GH-541.md` is proportional and accurate (Outcome, What changed, Verification, Limits), correctly identifies `aside[data-nv-context]` / `[data-nv-ticket-detail]` as the real delete location, records the 600/880 breakpoints, z-index stack, and honest full-gate result, and links to the living doc. `docs/features/current/support-chat.md` describes the new layout behavior and preserved left/full-screen/edit-view behavior. `docs/features/README.md:289` adds the index entry. `docs/known-issues.md` extends the existing GH-510 flake entry with GH-541 evidence instead of adding a duplicate. `docs/import-manifest.json` adds a GH-541 `aenderungen` entry listing all seven files and refreshes `bin/web/nova.css` bytes (147208 → 148334) and SHA-256 (`f23d428d…` → `a1926bb9…`); supplied `check-import-manifest.py` OK corroborates this. No secrets or personal paths were found in the changed content.

### Blockers

None. No Critical, High, or Medium findings.

### Minor suggestions (optional, non-blocking)

1. `docs/features/GH-541.md` ("Left-side chat and full-screen chat are excluded from the shift/lowering rules") and `docs/features/current/support-chat.md:34-36` slightly overstate the full-screen exclusion: the `min-width: 600px` launcher shift excludes only `side="left"` and `state="open"`, so a closed/minimized launcher is still shifted when `data-nv-chat-size="full"`. Only the full-screen *open panel* is excluded from the shift and z-index lowering. Tighten the wording if touched later.
2. `docs/features/README.md:289` inserts GH-541 between GH-462 and GH-490; moving it after GH-496 would keep that list in numeric order.
3. `docs/known-issues.md:89-92` could note that GH-541 hit `test_post_project_guide_saved_skipped_and_retracked` (a different test method from GH-510's `test_get_setup_returns_no_project_guide_by_default`) under the same module-level signature, and that a full-gate run on the unchanged baseline was not performed.
4. `AssistantLauncherOverlapTest` verifies launcher reachability after the panel closes (`test_work_ui.py:1286-1312`) but does not explicitly assert that the *shifted* launcher is clickable while the context panel is open; adding such a check would strengthen AC3.

### Strengths

- Minimal, pure-CSS fix reusing the existing `--nv-toast-context` variable and the established z-index stack (64–70), with no JS or production logic changes.
- Breakpoints are derived from real geometry (420 px panel + 420 px chat + 16 px gaps ⇒ 880 px shift threshold; 600 px minimum for shifted launcher; bottom padding below 600 px).
- Tester-owned browser coverage is genuinely behavioral: real `elementFromPoint`, viewport bounds, real centre mouse click, confirmation dialog content, stability polling, German-language fixture to reproduce the exact defect, and strict fixture teardown.
- Honest verification reporting and no baseline/check weakening.

### Review limitations

Shell/git commands were denied, so the change set was verified by full recursive comparison with the scratch baseline rather than `git diff`; no tests or gates were re-run by this reviewer. All results cited from tester/coder/coordinator are supplied evidence, assessed for plausibility against the code and diff.

Verdict: PASS
