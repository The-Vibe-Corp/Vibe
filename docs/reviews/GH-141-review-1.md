# Independent read-only review — work package GH-141

**Package under review:** GH-141 — "feedback to GH-132 — We need the Screenshots in English, everything else is fine."
**Branch / start commit supplied:** `feature/m0p/gh-141` from `c067b34`.
**Change set reviewed:** `git diff c067b34` plus new `docs/features/GH-141.md`, `tests/unit/test_screenshot_gallery.py`, `tests/unit/test_i18n_coverage.py`, ten regenerated `docs/screenshots/*.png`, and edits to `bin/web/i18n.js`, `docs/import-manifest.json`, `docs/AGENTS.md`, `docs/SCREENSHOTS.md`, `docs/WORKFLOWS.md`, `docs/features/GH-132.md`, `docs/trilium-index.md`. `TICKET-GH-141.json` was treated as runtime state and excluded from the change set.

## Short summary

The package's intent is correctly implemented in substance: the ten documentation screenshots were regenerated against an English interface (`html lang="en"`, English Home labels, English captions), the missing English UI dictionary entries were added in `bin/web/i18n.js` (plus the Home-view search-counter extension in `bin/web/nova-home.js`), the gallery and workflow docs were moved to English labels, the import-manifest entry was refreshed, a delivery record was added, and two feature-oriented test modules were added. The supplied verification chain is coherent (focused run 7/7 OK, quick OK, import-manifest OK with 71 files matching, full run exit 7 with four failures later shown to be pre-existing by clean-clone signature comparison).

## Finding counts by severity

- Critical: 0
- High: 0
- Medium: 0
- Minor: 2 (one optional i18n suggestion, one documentation-process note)

No required fixes are outstanding.

## Acceptance criteria

1. **Ticket fulfilled — screenshots in English, no unrelated scope creep — PASS.**
   - Location: `docs/screenshots/*.png` (ten captures), `bin/web/i18n.js`, `docs/SCREENSHOTS.md`, `docs/WORKFLOWS.md`, `docs/AGENTS.md`.
   - Evidence: supplied visual inspection (English chrome, populated fictional data, light/dark palettes, no empty states, disclosed catalogue-data nuance such as `je 1 Mio. Tokens`). Change set contains only i18n strings, docs, tests, assets, and manifest entry — no production logic changed. In-scope file set as supplied.

2. **Acceptance evidence sound — PASS (with documented pre-existing full-run failures).**
   - Location: `docs/features/GH-141.md` (Verification section).
   - Evidence: focused run `python3 -m unittest tests.unit.test_screenshot_gallery tests.unit.test_i18n_coverage -v` → `Ran 7 tests ... OK`; `bash scripts/verify.sh quick` → OK; `python3 scripts/check-import-manifest.py` → OK (71 files); `git diff --check` clean; `bash scripts/verify.sh full` → 2837 tests, 67/81 modules, exit 7, four modules (`test_github_issues`, `test_license`, `test_release`, `test_repository_hygiene`) reproduced identically at clean clone of `c067b34`. Counts reconcile: GH-132 final full run 2830 tests + 7 new tests = 2837.

3. **Tests genuine and not weakened — PASS (minor dimension-bound observation).**
   - Location: `tests/unit/test_screenshot_gallery.py`, `tests/unit/test_i18n_coverage.py`.
   - Evidence: assertions reviewed — German-label absence in captions, stale-intro absence, PNG signature/size/dimension guards, link resolution, Home-view English value resolution, literal `tr()` key coverage with a >100-entry/>100-key collection guard. Red phase was documented (gallery and i18n audit initially failed; audit red confirmed via isolated copy). No weakened assertions found. Note: the new gallery PNG validity lower bounds (width ≥ 400, height ≥ 300) are looser than the previously documented capture range from GH-132 (2176×940–2800×2246); the module docstring justifies this as intentional (no pinned dimensions).

4. **Docs accurate and feature-oriented — PASS (minor process note).**
   - Location: `docs/features/GH-141.md`, `docs/SCREENSHOTS.md`, `docs/WORKFLOWS.md`, `docs/features/GH-132.md`, `docs/trilium-index.md`.
   - Evidence: gallery now states English interface and uses English labels; GH-132 record carries a supersession note; Trillium note `CHhQNHryOleC` ("GH-141 — Screenshots auf Englisch") exists and was read back (German content, created/updated during the package window, parent `IjRpjYJTtqam` = Features).
   - Minor note: `docs/features/GH-141.md` (line ~81) references `docs/reviews/GH-141-review-*.md`, which did not exist in the worktree at review time; the independent review report is to be saved there by the coordinator and the delivery record updated post-review.

5. **i18n additions correct — PASS (minor optional suggestion).**
   - Location: `bin/web/i18n.js` (English dictionary additions), `bin/web/nova-home.js` (Home-view extend for the search counter).
   - Evidence: i18n coverage test green in final state; Home-view label test green; English values differ from German source keys. Optional suggestion: pin-toggle aria-labels in `bin/web/nova-home.js:93` are hardcoded German (`'Projekt abheften'` / `'Projekt anheften'`) and bypass `tr()`; attribute-only, therefore not visible in captures, but a genuine English-mode i18n/accessibility gap worth routing through the dictionary later.

6. **Import manifest consistent — PASS.**
   - Evidence: `python3 scripts/check-import-manifest.py` → OK; 71 files match. `bin/web/i18n.js` entry (`bytes: 161025`, `sha256: 42c3d93e…`) matches the current file (check OK). GH-141 change entry updated for `bin/web/i18n.js`.

7. **Full-run baseline comparison credible — PASS.**
   - Evidence: full run final state vs. clean clone of `c067b34` with same `.vibe/project.env` → identical four failure signatures; no baseline/gate config changed.

8. **Commit readiness — NOT VERIFIED in this session (Git access denied).**
   - `TICKET-GH-141.json` still showed `state: "in-progress"` with empty `commit`/`test`; coordinator commit + ticket-state update remain pending per platform workflow.

## Findings

- **Required fixes:** none.
- **Optional suggestions:**
  1. Minor: `bin/web/nova-home.js:93` — pin action aria-labels bypass `tr()` with German literals; English captures are unaffected (attribute-only), but an optional follow-up could add dictionary entries.
  2. Minor: `docs/features/GH-141.md` review-section link target `docs/reviews/GH-141-review-*.md` not yet present; process note only.

## Reviewed change set and verification limits

- Reviewed working tree on `feature/m0p/gh-141` (start commit `c067b34` supplied); complete change set inspected via permitted read/grep/glob tools and the Trilium MCP (read-only).
- **Checks not run by me:** any `shell`/`git` command (permission denied for the whole session), re-running unittest/verify scripts, recomputing hashes, visual re-inspection of PNGs (model does not support image input). All test/check evidence above was supplied, read back from the delivered files, and was not independently re-executed in this session.

## Verdict

Verdict: PASS
