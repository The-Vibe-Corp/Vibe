# Review Report — GH-338 "from development folder in ui" (Round 1)

**Worktree:** `/var/log/custom/vibe/worktrees/vibe-GH-338-i_qktgm2`, branch `feature/korbat/gh-338`, start commit `3ac2dc2`.
**Change set inspected:** `git status --short` shows exactly the eight package paths — modified `bin/web/nova-setup.js`, `bin/web/nova.css`, `docs/handbuch.md`, `docs/features/current/projects.md`, `docs/import-manifest.json`, `tests/browser/test_setup_on4_ui.py`, `tests/unit/test_setup_i18n.py`, plus new `docs/features/GH-338.md`. Full `git diff 3ac2dc2` reviewed for all seven modified files; the new file read in full. No unstaged extras, no backend/`src/` changes.

## What I inspected beyond the diff

- `bin/web/nova-core-base.js` (`api()`, `el()`, `tr()`), `bin/web/nova-setup.js` (render/load/refresh paths, i18n extend blocks, `nvSetupExamplePath`), `src/vibe/vibe_web.py` (`/api/paths` route, `_get_paths`), `src/vibe/vibe_paths.py` (`Paths` fields, `as_dict()`, `@functools.cache` on `current()`), `tests/browser/test_setup_ui.py` (`SetupUIBase` isolation), `tests/unit/test_setup_i18n.py` helpers, `scripts/check-import-manifest.py`, and `TICKET-GH-338.json` (ticket text).
- Greps confirming no stale references to the removed example remain in `bin/web/` or tests.

## Criteria evidence

- **UI shows the actual setup values (ticket core).** Implemented: `renderWorkspaceSetup()` (nova-setup.js:3135–3159) renders `[data-nv-workspace-setup]` with one row per role keyed `data-nv-workspace-setup-path="workspace|install|runtime|data"`, literal values inserted as text nodes via `el()` (`createTextNode`, nova-core-base.js:90–94 — no injection path). Source: existing authenticated `GET /api/paths` → `_get_paths` (vibe_web.py:1526, 1901–1904) → `Paths.as_dict()`, which contains all four fields (vibe_paths.py:308–314). Verification: the browser test first asserts via the API that the route reports the isolated instance's own `VIBE`/`VIBE_INSTALL`/`VIBE_RUNTIME`/`VIBE_DATA` (test_setup_on4_ui.py:169–187, realpath comparison), then asserts per row: label in the UI language, exactly one row, visible, and the instance's actual path present (lines 190–238), in DE and EN at 390 px. This reproduces the ticket scenario (manual install with custom dirs) and cannot be satisfied by a generic example.
- **Generic example removed; OS example only as placeholder.** The `nv-workspace-example` paragraph is deleted; the input keeps `placeholder: nvSetupExamplePath()` (nova-setup.js:3162–3166). Grep shows no remaining `nv-workspace-example` / `Beispiel:` reference in `bin/web/` or tests; the `'Beispiel: {{path}}'` key was removed from both i18n maps in the same change, keeping en/de parity intact.
- **Failure fallback.** `loadSetupPaths()` (nova-setup.js:3257–3281) mirrors the existing `loadRoots()` pattern exactly: stale-token guard, loading guard, 403 silent return, error note on failure, panel re-render only when the step is selected. Both load triggers (step select at :4036, `refresh()` at :4107) are consistent. Verification: the 500-route test asserts the default root row is visible and the input plus add/scan/browse controls exist, are visible and enabled, with no horizontal scroll and no JS errors (test_setup_on4_ui.py:270–306).
- **No backend change, no writes, no commands.** The diff touches no `src/` or `scripts/` files; the only new network call is the read-only, token-authenticated GET; `_get_paths` resolves paths without side effects.
- **i18n / a11y consistency.** Six new keys registered in both `VIBE_I18N.extend` maps; the unit test asserts presence, non-emptiness, exact EN values and DE identity (test_setup_i18n.py:288–312), and `_translation_maps()` covers all frontend dictionaries including the setup module's block. `aria-describedby` moved from the removed `nv-workspace-example` to `nv-workspace-setup`, whose `id` exists in all three render states (values/error/loading), alongside `nv-workspace-error`, which is always rendered (hidden when empty) — no dangling reference; this is slightly stronger than before.
- **CSS at 390 px.** `min-width: 0` chain (parent `.nv-workspace` already sets it), `overflow-wrap: anywhere` + `word-break: break-word` on the value, no stale selectors. Verified behaviorally by `assert_no_horizontal_scroll` with real long temp-dir paths in DE and EN.
- **Documentation.** `handbuch.md` and `docs/features/current/projects.md` match the implementation (values from `/api/paths`, placeholder-only example, non-blocking note, route listed). The stated limitation in `docs/features/GH-338.md` is technically accurate: `vibe_paths.current()` is `@functools.cache`d (vibe_paths.py:749–764), so a running dashboard keeps its resolved paths, and `profiles.prod` is a real config location (vibe_paths.py:54–56, :481).
- **Manifest.** New `aenderungen` entry plus updated bytes/SHA-256 for exactly the two web assets, validated by the supplied `verify.sh package` run (exit 0; `check-import-manifest.py` recomputes size and hash for every in-scope file). I could not recompute hashes myself (read-only, git-only tooling) — this is supplied check output, which is acceptable evidence.
- **Scope discipline.** All eight files serve the ticket. The renamed browser test replaces the obsolete example assertion with a strictly stronger one (instance's real values vs. a generic `Beispiel` prefix); neighboring tests (`add/scan/remove` checksums, too-broad-path error) are untouched — no weakened checks.

## Findings

No Critical, High, or Medium findings.

**Minor (suggestions, non-blocking):**
1. `tests/browser/test_setup_on4_ui.py:270–306` — the HTTP-500 fallback test proves the step stays usable but does not assert that the failure note (`[data-nv-workspace-setup-error]`) is visible or that no value rows are shown. Suggestion: add one locator assertion so the "a short note replaces the values" half of the agreed fallback is pinned too. The implementation clearly renders it (nova-setup.js:3148–3152); this is test-strength only.

**Evidence notes:** Check results (4+19 targeted tests, adjacent 7+3, package, full: 4006 tests, 123/123 modules, exit 0; red-run before implementation) are supplied by the tester and were not rerun by me — per review rules this is not a finding. No material evidence gaps; the change set was fully established and inspected.

Verdict: PASS
