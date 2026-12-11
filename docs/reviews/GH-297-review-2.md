# GH-297 Independent Review — Focused Re-Review (round 2)

**Scope:** re-review of the fixes for the two Medium findings and one Minor documentation finding from round 1, in the GH-297 package worktree. Read-only.

## Medium 1 — Ubuntu platform normalization: resolved

- `src/vibe/vibe_guides.py:314-319`: the default (non-injected) branch now calls `_family_from_release({"ID": vibe_distro.detect()})`, so the raw alias `ubuntu` maps to `debian` via `_DEBIAN_IDS` and yields `linux-debian`. Injected-path behavior at `:320-328` is unchanged.
- `tests/unit/test_guides.py:395-412` patches `vibe.vibe_distro.detect` (and `is_immutable`), calls `detect_platform(system="Linux")` with no `os_release`, asserts `detect` was actually called and that `ubuntu→linux-debian`, `fedora→linux-fedora`. `mock` is imported at line 21. This closes the gap that let the earlier injected-only tests mask the defect.

## Medium 2 — stale remaining error on visibility return: resolved

- `nova-setup.js:778-790`: `guideRemainingFromCard()` returns `''` when `return_state.state === "done"`; `refreshGuideRemaining(id)` recomputes only an already-displayed line, so no error is invented before a first check.
- `:1074` reuses the same helper in `runGuideCheck`. `:3011-3023`: `refresh()` (the visibilitychange path) captures the mounted guide, reloads guides, calls `refreshGuideRemaining`, then re-renders. `:2935-2939`: `selectStep` clears remaining state on step change.
- `tests/browser/test_guides_ui.py:577-612` first produces a real remaining line, fixes the external condition while hidden via `mark_done()` (`:302-307`), and asserts done + no remaining element within 3 s — shorter than the 5 s poll, so it specifically exercises the immediate refresh path.

## Minor — handbook: resolved

`docs/handbuch.md:112` now states skip stores `waiting`, resume removes the entry, and the unsupported "Zurücksetzen" claim is gone.

## Manifest: refreshed

`docs/import-manifest.json:3063-3065` (`nova-setup.js`, 165552 bytes) and `:3508-3510` (`vibe_guides.py`, 17092 bytes) carry updated sizes/hashes; supplied `check-import-manifest.py` result is OK for 131 files.

## Assessment

No new material issue was introduced: the fixes are localized, use existing helpers, and the new assertions target the correct code paths. Earlier optional suggestions (e.g. an explicit `vibe:langchange` browser case) remain optional. Supplied check results (37 unit / 12 browser OK) were not independently rerun; verification is code inspection plus supplied evidence.

Verdict: PASS
