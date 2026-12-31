## Scope/Reviewed state

Independent read-only review of work package `GH-449` in `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-449-53_fwrcp` (branch `feature/m0p/gh-449`, start commit `28e6d81e9cafa95945115c8827838c0915ed7ccc`, working tree as observed during review). No files were changed, no commits were created, and no tests were rewritten.

Reviewed inputs: `TICKET-GH-449.json`, `AGENTS.md`, `SPEC.md`, the project instructions, and the full named change set: `src/vibe/vibe_results.py`, `src/vibe/vibe_services.py`, `bin/web/nova-project-actions.js`, `bin/web/nova-setup.js`, `bin/web/i18n.js`, `tests/unit/test_results.py`, `tests/browser/test_results_ui.py`, `tests/browser/test_setup_on4_ui.py`, `docs/features/GH-449.md` (new/untracked), `docs/features/README.md`, `docs/features/current/ui-shell.md`, `docs/features/current/work-packages.md`, `docs/handbuch.md`, and `docs/import-manifest.json`. Review was code/doc/manifest inspection; I did not rerun tests.

## Summary

The implementation matches the ticket. The parser keeps heading-based criteria behavior and adds a safe checkbox-only fallback for legacy descriptions without a criteria heading. The backend exposes `has_run` and `github_configured` and counts a recorded proof commit as one commit. The result card renders commit/file counts without the old contradiction, distinguishes unknown PR from not-configured local-merge projects, and shows the "finished agent is not applied" hint only when run evidence exists. The setup template now stores the canonical `## Akzeptanzkriterien` section. Tests and living docs cover the requested cases. No blocking defect found.

## Findings

### Minor

- **[Minor] `has_run` does not count `RunRegistry` entries directly (conservative false negative possible).**
  Evidence: `src/vibe/vibe_results.py:319-355` computes `has_run` from `vibe_tickets.sessions_of(record)`, ticket evidence fields (`commit`/`test`/`pr_url`), `WorktreeRegistry`, and `SessionRegistry`; it does not consult `RunRegistry`. The documented/covered evidence sources are present, and the ticket risk was false positives on "Bereit" without a run, so this is conservative rather than misleading.
  Required fix: None for GH-449. If a run can exist with only a run-registry entry and no session/worktree/ticket evidence, consider including that source in a follow-up.

- **[Minor] No explicit unit test for `pr_url`-only `has_run` evidence.**
  Evidence: `src/vibe/vibe_results.py:331-334` treats any non-empty `commit`/`test`/`pr_url` as run evidence; `tests/unit/test_results.py:668-685` covers commit-only and test-only, but not `pr_url`-only. The path is trivial and the browser fixture relies on PR/test evidence in existing cases.
  Required fix: None for GH-449. A small unit case would make the pr_url branch explicit.

No Critical/High/Medium findings.

## Acceptance criteria assessment

- **Setup template creates canonical format with `## Akzeptanzkriterien`: PASS.** `bin/web/nova-setup.js:4675-4678` composes the saved description as goal + `## Akzeptanzkriterien` + `- [ ]` lines; `tests/browser/test_setup_on4_ui.py:1412-1425` asserts the heading and checkbox lines are stored.
- **Parser recognizes existing `- [ ]` checklists without the heading and renders criteria with check/cross + evidence: PASS.** `src/vibe/vibe_results.py:103-149` keeps section parsing (`CRITERIA_HEADINGS`, same/higher heading boundary) and adds a checkbox-only whole-description fallback when no heading is found; `tests/unit/test_results.py:191-213` covers the legacy checklist and ignores plain bullets/empty checkboxes; `tests/browser/test_results_ui.py:540-574` verifies rendered marks, no raw checkbox line, no plain bullet treated as criterion, and evidence shown.
- **Existing commit/file data no longer shows contradictory "Änderungen: unbekannt": PASS.** `src/vibe/vibe_results.py:231-244` returns `commits: 1` for a proof commit; `bin/web/nova-project-actions.js:575-612` renders commit and file counts independently and emits a single "unknown" only when both counts are absent; `tests/unit/test_results.py:289-304,752-771` and `tests/browser/test_results_ui.py:575-607` cover proof-commit count and the no-contradiction UI case.
- **"Pull Request" hidden/replaced by "not configured (local merge)" when no GitHub remote/config exists: PASS.** `src/vibe/vibe_results.py:288-316` detects GitHub config/remote locally (no network/cache); `bin/web/nova-project-actions.js:600-609` shows the PR link when present, otherwise "Pull Request: unbekannt" only for `github_configured === true`, else "Pull Request: nicht konfiguriert (lokaler Merge)"; `bin/web/i18n.js:116-117,163-164` provides DE/EN text; `tests/browser/test_results_ui.py:608-674` covers both states in DE/EN.
- **"Ein fertiger Agent bedeutet noch nicht..." shown only when at least one run/evidence exists; not on "Bereit" without run: PASS.** `src/vibe/vibe_results.py:319-355` defines `has_run` conservatively; `src/vibe/vibe_services.py:421-422` exposes it; `bin/web/nova-project-actions.js:526-529` renders the hint only for `data.has_run === true`; `tests/unit/test_results.py:641-714` and `tests/browser/test_results_ui.py:812-849` cover ready-without-run (no hint) and evidence cases.
- **Unit and browser tests cover both markdown formats and the "Bereit" state: PASS.** Unit coverage includes heading format, legacy no-heading checkbox format, no-heading/no-checkbox empty result, and ready-without-run `has_run=false` (`tests/unit/test_results.py:157-245,641-656`). Browser coverage includes legacy no-heading rendering, ready-without-run no hint, and DE/EN PR-state rendering (`tests/browser/test_results_ui.py:540-674,812-849`).

## Verification review

Observed runs reported by the handoff were plausible and match the changed surface; I did not rerun them:
- Red before implementation (test-first evidence): `tests.unit.test_results` red (`Ran 42, FAILED (failures=10, errors=9)`); focused browser cases red (`Ran 5, FAILED (failures=7)`); setup browser case red (`Ran 1, FAILED (failures=1)`), with failures matching the intended missing fields/behavior.
- Green after implementation: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.unit.test_results -v` (`Ran 42, OK`); `PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/ms-playwright" PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.browser.test_results_ui -v` (`Ran 18, OK`); focused setup browser case (`Ran 1, OK`); `tests.unit.test_i18n_coverage tests.unit.test_setup_i18n` (`Ran 27, OK`); backend regression `tests.unit.test_demo tests.unit.test_error_keys_backend` (`54 OK, 1 skipped`); `tests.unit.test_import_manifest` (`8 OK`); `bash scripts/verify.sh quick` (exit 0, fully green); `bash scripts/verify.sh package` (exit 0, fully green).

Review checks: change set is limited to the listed files plus the new `docs/features/GH-449.md`; manifest contains the GH-449 aenderungen entry and updated hash/size records for the five changed program files (`docs/import-manifest.json:4-22,3765-3768,3845-3848,3899-3903,4175-4178,4205-4208`); no baseline manipulation or secret/config leakage observed.

Verdict: PASS
