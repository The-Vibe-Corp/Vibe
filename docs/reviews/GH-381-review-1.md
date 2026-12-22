# Independent Review — GH-381 ("Settings-Reiter schalten nicht um")

Round 1 · Reviewer: code-reviewer · Start commit: `469b114` · Branch: `feature/m0p/gh-381`

## Summary

The change set fixes the reported behaviour with a minimal, root-cause-oriented edit: the static `--nv-top-h` token is replaced by the *measured* header height, and the tablet-width settings-nav buttons are content-sized again. The anchor-with-scroll approach is explicitly permitted by the ticket. All acceptance criteria are covered by a purpose-built browser test that exercises every section at all three relevant viewports with real mouse clicks; the supplied red/green and regression outputs are consistent with the code.

**Finding counts:** BLOCKER 0 · MAJOR 0 · MINOR 0 · NIT 2 (optional). No required fixes.

## Acceptance criteria

| Criterion | Status | Location / evidence |
|---|---|---|
| Every tab brings its section visibly into the foreground; all named viewports | **MET** | `bin/web/nova-core-shell.js:335-357` (measured height, observer), `bin/web/nova.css:2185` (`width:auto`). Test `tests/browser/test_settings_ui.py:4407-4552`: `click_order` at `:4429-4430` covers all 7 sections with direction reversals; loop at `:4522-4523` covers 1440×900, 800×600, 390×844; real `page.mouse.click()` on the button centre at `:4537`; `in_foreground()` at `:4509-4520` requires the `<h2>` not hidden, inside the viewport and below header/nav (`obscuredBottom`). Supplied green run: `Ran 1 test in 5.475s / OK`. Ticket permits anchors with scroll as an alternative to real tabs. |
| Root cause correct; smallest sensible change; no side effects from the inline `--nv-top-h` | **MET** | Baseline comparison: `nova.css:76` token `4.25rem` (68 px); `nova.css:2002` wide rule `width:100%`; baseline media rule (`:2185`) lacked `width`, so buttons inherited 100%. Fix adds exactly `width: auto; ` (byte delta +13, matching the manifest) and ~22 lines of measurement. All 11 consumers of `--nv-top-h` (`:828, :952, :1816, :1819, :1986, :1990, :2009, :2051, :2172, :2187, :3182`) are offsets *below* the header (toasts, context, editview, sticky nav, scroll-margin) and correctly follow the real header. No feedback loop: `.nv-top` (`:436-447`, `:909`, `:915`) does not consume the token, so the observer callback cannot resize its own observed element. |
| Multiple `initChrome()` → duplicate observers/listeners/leak | **MET** | `initChrome` is called exactly once: `nova-core-shell.js:948` inside `boot()`, and `nova-boot.js:9` calls `boot()` once. No other call site in the repository. The exported symbol is unused elsewhere. A hypothetical second call would duplicate listeners, but that is pre-existing behaviour of every listener in `initChrome`, not introduced by this change. |
| Behaviour preserved: feature gating, `pin()`/`syncScroll()`, `aria-current`, language switch, existing settings tests | **MET** | The nav controller in `nova-settings-base.js:92-238` (gating `:199-216`, `pin` `:137-141`, `syncScroll` `:218-233`, `scrollIntoView` patch `:102-113`) is untouched by the diff. Supplied regression runs: 13 settings/structure/feature tests OK; `ShellAndEditViewTest` 7 tests OK. Language changes are covered by the `ResizeObserver` on the header. |
| Completeness: manifest, feature doc, known issues, ticket/commit convention | **MET** (two NITs below) | `docs/import-manifest.json:2-14` GH-381 entry; hash entries for both changed program files refreshed (JS 37694→38471 bytes, CSS 142130→142143 bytes, both SHA-256 changed). `docs/features/GH-381.md` documents outcome, change, boundaries, red/green evidence and valid links (`GH-57.md:75`, `current/ui-shell.md:196`). `docs/known-issues.md:163-182` records the three pre-existing browser failures with baseline evidence. Commit convention not yet observable (see limits). |

## Findings

### Required fixes
None.

### Optional suggestions (non-blocking)

- **NIT — manifest changelog completeness.** `docs/import-manifest.json:5-11` lists the GH-381 `dateien` but omits `docs/known-issues.md`, which was modified in this package; earlier entries (e.g. GH-369 at `:28`) do list it when changed. The `check-import-manifest.py` gate does not enforce this, and the entry is unused for hashing. Suggest adding the file for a consistent change record.
- **NIT — remaining hard-coded below-header offsets.** `bin/web/nova-settings-base.js:224` still uses `line = window.innerWidth < 1024 ? 150 : 190`, and `nova.css:2187` uses `calc(var(--nv-top-h) + 3.75rem)` (desktop `:2009` uses `var(--nv-space-6)`). After the tablet header grows to 104 px, the sticky nav bottom is ≈152 px, so the fixed `line = 150` sits essentially at the nav bottom rather than below it; scroll-driven `aria-current` can flag a section ~2 px before it clears the bar. This is pre-existing, outside the click acceptance, and not user-visibly broken. Consider deriving it from `--nv-top-h` if scroll-sync precision is ever revisited.

## Reviewed change set and verification limits

Reviewed the complete supplied set against start commit `469b114`: `bin/web/nova-core-shell.js`, `bin/web/nova.css`, `tests/browser/test_settings_ui.py`, `docs/import-manifest.json`, `docs/features/GH-381.md`, `docs/known-issues.md`, cross-checked file-by-file against `…-baseline`. No other files were observed.

Verification limits: shell/Git access was blocked for this read-only reviewer, so it could **not** independently run `git status`/`git diff`, `check-import-manifest.py`, `scripts/verify.sh quick`, or the Playwright suites, and could not recompute SHA-256 values. All red/green test outputs and the `verify.sh quick` result (exit 0, 137 files consistent) are **supplied evidence**, not reviewer reruns; they were verified only for internal consistency with the code (e.g. byte deltas, broken-down assertions, matching failure geometry). The three pre-existing failures in `McpLayoutTest` / `McpTest` / `ParityTest` are likewise only supported by the supplied baseline reproduction. The `GH-381:` commit prefix and ticket-state update cannot be checked yet: the working copy is uncommitted and `TICKET-GH-381.json` still shows `state: in-progress`, `commit: ""`.

## Post-PASS record correction

The first NIT was applied after this PASS: `docs/known-issues.md` was added to the GH-381 `dateien` list in `docs/import-manifest.json`. No production code, test or behaviour changed; `python3 scripts/check-import-manifest.py` was rerun and stays green.

Verdict: PASS
