# GH-296 review

**Ticket:** GH-296 — ON-8 Installationspfad und Dokumentation
**Branch:** `feature/m0p/gh-296` · **Starting commit:** `134b65e` · **Date:** 2026-12-11
**Reviewer:** code-reviewer (independent, read-only)
**Worktree:** `/home/vibe/vibe-logs/worktrees/vibe-GH-296-g4_q2hg1`

## Scope

Complete working-tree change set:

- Modified: `README.md`, `bin/web/nova-setup.js`, `bin/web/nova.css`,
  `docs/GLOSSARY.md`, `docs/INSTALLATION.md`, `docs/handbuch.md`,
  `docs/import-manifest.json`, `install-vibe.sh`, `scripts/setup-vibe.py`,
  `tests/unit/test_setup_i18n.py`, `tests/unit/test_setup_vibe.py`,
  `docs/features/GH-296.md`, `docs/baseline.md`, `docs/trilium-index.md`,
  `docs/features/current/install-release.md`
- New: `docs/OPENCODE.md`, `docs/features/GH-296-assistent.png`,
  `docs/features/GH-296-assistent-de-mobil.png`,
  `tests/browser/test_setup_screenshot.py`

## Evidence supplied to the reviewer

- `bash scripts/verify.sh quick` → exit 0 (124 manifest files, syntax check, secret scan)
- `bash scripts/verify.sh full` → exit 0, verdict `BASELINE-OK`: 3785 tests,
  112/119 modules passed, 7 known baseline modules (`test_bazzite_starter`,
  `test_github`, `test_github_runner`, `test_install_lifecycle`,
  `test_private_server`, `test_project_view`, `test_sandbox`), no regression
- `tests.unit.test_setup_vibe` → 101 OK; `test_setup_i18n` + `test_i18n_coverage`
  → 16 OK; `test_setup` → 27 OK; `test_setup_opencode*` → 44 OK;
  `test_baseline_inventory` → 8 OK
- Browser: `tests.browser.test_setup_ui` → 17 OK;
  `tests.browser.test_setup_screenshot` → 2 OK (writes both PNGs)

## Round 1

Verdict: **CHANGES REQUIRED** (0 Critical, 0 High, 1 Medium, 2 Minor suggestions).

Acceptance criteria 1–7 and all i18n, test-quality, security and Trilium checks passed.
Criterion 8 was partial because of the Medium finding.

**Medium finding:** `docs/features/current/install-release.md` still described the
pre-ticket behavior: it claimed `install-vibe.sh` requires `VIBE` and that the
workspace prompt was unchanged, contradicting the new installer contract and the
project rule to update living documentation when a feature's operation changes.

**Minor suggestions (optional):**
1. `default_target` and `default_workspace` in `scripts/setup-vibe.py` are dead code
   without callers but duplicate the live workspace resolution.
2. The post-install browser start treats only an exception from `opener()` as a
   failure; `webbrowser.open()` can also return `False`.

## Resolution

The living document was updated to match the implementation: optional `VIBE` and
the documented `~/vibe-workspace` default (configuration wins), `--lang de|en` with
English fallback, the early Python check, copyable per-OS install commands, the
completion message with start, `/api/health` wait and `#/setup`, the manual address
on failure, `--no-start`, the refreshed manifest count (124), the current date and a
Records link to GH-296. `bash scripts/verify.sh quick` was re-run after the edit:
exit 0.

## Focused re-review

The Medium finding is resolved; no wrong paths, broken links or code-contradicting
statements were introduced. A remaining stale number in the discrepancy note was
corrected editorially afterwards (72 → 124). The two Minor suggestions stay
optional and are handled as a separate cleanup pass.

Verdict: PASS
