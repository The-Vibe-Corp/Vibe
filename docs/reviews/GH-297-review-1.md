# GH-297 Independent Review — Report (round 1)

**Reviewed change set:** branch `feature/m0p/gh-297`, starting commit `23a193f`, working tree (14 modified + 6 new files). Contract: `GH-297-contract.md` v1. Complete diff and all new files inspected directly.

**Summary:** The implementation is substantial and well-structured. Safety boundaries (no clipboard read, no automatic key save, allowlisted HTTPS links only, no privileged command execution, no secrets in `setup.json` or responses) are implemented and covered by meaningful assertions. DE/EN data packages and i18n chrome strings are complete. Two Medium correctness gaps were found; one Minor documentation inaccuracy. **Findings: Critical 0 / High 0 / Medium 2 / Minor 1.**

## Acceptance criteria

| Criterion | Status | Evidence |
|---|---|---|
| Guide data packages (6 files, schema/keys/steps/links/platforms) | PASS | `data/guides/*.json`; `vibe_guides.py:138-235` validation; `test_guides.py:124-291` |
| Backend load/catalog/detect/commands/return-state/card | PASS (see Finding 1) | `vibe_guides.py:238-476`, `vibe_distro.py:99-139`; `test_guides.py:293-576` |
| `setup.json` `cards` persistence, checksum, conflict | PASS | `vibe_setup.py:98-120,195-229,633-684`; `test_setup.py:425-483`; `test_guides.py:578-628` |
| `GET/POST /api/guides`, token/host/origin/CSRF | PASS | `vibe_web.py:2138-2211`, routes `:1444,1504`, dispatcher `:1687-1700,1721-1731` |
| Frontend DOM contract, DE/EN, keyboard, 390px | PASS | `nova-setup.js:714-1100,3310-...`, `nova.css:3243-3385`; `test_guides_ui.py:455-835` |
| Poll every 5 s, pause hidden, resume visible, clear on unmount | PARTIAL (see Finding 2) | `nova-setup.js:131-144,977-1018,3046-3052`; `test_guides_ui.py:532-564,629-646` |
| Installer/README/handbook guidance | PASS (see Finding 3) | `scripts/setup-vibe.py:689-806,1366-1372,2558-2571`; `README.md:61-68`; `docs/handbuch.md:102-114` |
| Tests prove claims, not weakened | PASS | `test_setup.py` strengthened (`cards` added to secret-shape assertion); mocks are contract-shaped and assertions check target/rel, state, focus, persistence, 390px |
| `docs/import-manifest.json`, `docs/features/GH-297.md` match reality | PASS | Manifest work-package entry + hashes for all changed/new program files; feature doc verification figures (209/11/11 unit, 11 browser, 131 files, quick exit 0) match supplied evidence |

Supplied check evidence (from orchestrator, not independently rerun by the reviewer): focused reruns green (38 + 33), `test_guides_ui` 11 OK, `check-import-manifest.py` OK 131 files, `verify.sh quick` exit 0. Full run exit 7 was attributable to four new signatures that were subsequently fixed; seven remaining failures are baseline-known and unchanged.

## Required fixes

### Medium — 1. Ubuntu resolves to `linux-generic` on the real platform-detection path
`src/vibe/vibe_guides.py:314-317` (default path, no injected `os_release`) calls `vibe_distro.detect()`, which returns the raw alias `"ubuntu"` (`src/vibe/vibe_distro.py:24`). Mapping at `vibe_guides.py:328-336` accepts only `debian`/`fedora`/`arch`/`suse`, so Ubuntu falls through to `linux-generic`. Injected-path tests (`test_guides.py:362-374`) use `_family_from_release()`, which maps `ubuntu`→`debian` (`vibe_guides.py:285`), so they pass and mask this.
**Consequence:** On Ubuntu the packages card reports `platform: linux-generic` and omits its platform section entirely (`_platform_info`, `vibe_guides.py:419-425`, finds no `linux` key in `packages.*.json`). The ticket requires per-distribution selection. Commands still happen to work via re-detection in `install_command(manager=None)`, so this is not a broken command, but the visible platform guidance is missing on the most common Linux desktop distro.
**Correction:** Normalize the `detect()` result (`ubuntu`→`debian`) before the family comparison, or parse `os-release` once in the default branch and route both branches through `_family_from_release()`. Add a unit case that exercises the default path (e.g. patch `vibe_distro.detect` to return `"ubuntu"`).

### Medium — 2. Stale "remaining error" survives an immediate visibilitychange return
`guideRemaining` is written only in `runGuideCheck` (`nova-setup.js:1061,1090`) and rendered at `:932-934`. The `visibilitychange` listener (`:3046-3052`) calls `refresh()` (`:2997-3009`), which reloads guides and re-renders but never recomputes/clears `guideRemaining`.
**Consequence:** After a failed check (e.g. missing `npm`, covered by `test_guides_ui.py:676-695`), fixing it externally and returning to the tab can briefly show a card in state `done` still displaying *"Weiterhin fehlende Pakete: npm"* until the next 5 s poll clears it. This contradicts the contract's "check immediately on `visibilitychange` to visible" for check-derived UI state.
**Correction:** In the visibility-change path (or in `refresh()`), recompute `guideRemaining` for the mounted card from the freshly loaded `return_state` before re-rendering, or clear it when `return_state.state === "done"`. Add a browser assertion that the remaining element is absent immediately after a successful return.

## Optional suggestions (do not block)

- **Minor — `docs/handbuch.md:112`** documents a card "Zurücksetzen" control and says "Später fortsetzen" stores the step *as skipped*. The UI only exposes skip→`wait` (stored `waiting`) and resume (`nova-setup.js:... nv-guide-skip/resume`); there is no card-reset button, and the general `POST /api/setup` reset does not clear `cards` (`vibe_setup.py:594-602`). Reword to "wartet auf externe Aktion" and drop the reset claim, or add the missing control.
- The feature doc (`docs/features/GH-297.md:52-58`) says `vibe:langchange` reloads cards; this works indirectly via the shell re-render (`nova-core-shell.js:272-277`) rather than a dedicated listener. Accurate in effect, but no browser test covers it — worth an explicit case.
- `POST /api/guides` accepts a non-string `guide`/`action` and relies on `set_card` to reject them; already safe, but a shape check would make the error code more predictable.

## Verification limits

Read-only review: no files edited, no tests executed. Findings are based on direct inspection of the full diff, untracked files, and supplied check output. `sha256sum` was not permitted by the shell policy, so manifest hashes were reviewed structurally; correctness of the 131-file comparison rests on the supplied `check-import-manifest.py` result. The German Trilium page is a coordinator responsibility per contract §8 and was not verified here.

Verdict: CHANGES REQUIRED
