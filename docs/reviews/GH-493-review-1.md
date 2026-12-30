## Review — GH-493 (independent, read-only)

### Change set reviewed
Base commit `2f7751f` (HEAD, unchanged); reviewed the complete uncommitted working-tree diff plus untracked `docs/features/GH-493.md` — 11 files:

- `src/vibe/vibe_services.py` — `result_info()` attaches `status` (`proven` / `unverified` / `open`) to each parsed criterion.
- `bin/web/nova-project-actions.js` — `criterionStatus()` fallback and `drawCriteria()` three-state rendering, outcome selection, source hint.
- `bin/web/i18n.js` — new result-card DE/EN keys, removed obsolete `"nicht vollständig belegt"`, reworded source hint.
- `bin/web/nova.css` — neutral marker/label styling, wrapping criterion layout.
- `tests/unit/test_results.py`, `tests/browser/test_results_ui.py` — updated exact-match expectations and expanded DE/EN coverage.
- `docs/features/GH-493.md`, `docs/features/README.md`, `docs/features/current/work-packages.md`, `docs/handbuch.md`, `docs/import-manifest.json`.

### Acceptance criteria — evidence

| Criterion | Status | Evidence |
|---|---|---|
| AC1 — done/merged package with `- [ ]` no longer shown as red ✗ / „nicht vollständig belegt" | Met | `nova-project-actions.js:694-703` yields „Nachweis vorhanden – Kriterien nicht einzeln geprüft" for `done`+test; markers `○` with `is-neutral` (`:677-679`), no `✗`. Browser `test_criteria_show_proven_and_unverified_labels_with_evidence`, `test_done_with_unchecked_criterion_is_evidenced_not_individually_checked` (DE/EN) explicitly forbid `✗✘✕☒` and the old wording. |
| AC2 — ≥3 states (open / not individually checked / proven), clearly separated from failure | Met | `vibe_services.py:416-428` maps `[x]`→`proven`, `[ ]`/bullet on `done`→`unverified`, otherwise `open`; `text`/`checked` preserved, `parse_criteria()` untouched. `nova-project-actions.js:650-685` renders distinct `data-nv-criterion-status` and labels „Nachgewiesen"/„Proven", „Nicht einzeln geprüft"/„Not individually checked", „Offen"/„Open"; no failure state for criteria. Unit `test_done_criteria_mark_checked_proven_and_the_rest_unverified`, `test_done_without_test_evidence_keeps_unchecked_criteria_unverified` (red-phase case), `test_non_done_criteria_mark_checked_proven_and_the_rest_open`; browser `test_legacy_checklist_without_heading_shows_proven_and_open_labels`. |
| AC3 — understandable source note, no error symbolism for „nicht einzeln geprüft" | Met | `nova-project-actions.js:711-712` and `i18n.js:121,128,175,182`: „Automatische Auswertung der Ticket-Checkboxen; keine Einzelprüfung je Kriterium." / „Automatic evaluation of the ticket checkboxes; no individual check per criterion."; `nova.css:3858-3868` uses `--nv-muted` for neutral states. `aria-hidden="true"` on the symbol plus a textual status label keeps the state accessible without relying on color/glyph. |
| AC4 — tests for `- [ ]`, `- [x]`, and done/merged | Met | Unit exact-dict assertions across all states (`test_results.py:744-752, 767-859, 1334-1339`); browser DE/EN cases on `AP-DONE`, `AP-PART`, `AP-FULL`, `AP-NOEV`, `AP-LEGACY`, `AP-BLOCK` (`test_results_ui.py:511-650, 839-949, 994-1030`). Supplied red phase failed for the missing `status` and for the old „nicht vollständig belegt"/✗ contract before implementation. |

### Honesty and regression checks
- `done` without `test` still produces „nicht belegt"/„not evidenced"; blocked stays „blockiert – nicht erledigt"/„blocked – not completed" first (`nova-project-actions.js:694-698`); `waiting-merge` yields „offen"/„open". Neither `waiting-merge` nor `blocked` is mislabeled as „Nachweis vorhanden" or „nicht einzeln geprüft" (`criterionStatus` gives `open` for non-done unchecked items).
- Outcome ordering preserves the GH-293/449 invariants (blocked → missing evidence → done evidence → open) without overclaiming per-criterion verification; the source hint discloses automatic checkbox evaluation with no individual check.
- Other callers unaffected: `vibe_web.py:1349-1358` (`_result_criteria_text` for the DRAFT prompt) reads only `checked`/`text`; `test_demo.py:398-411` asserts `checked` only; `vibe_web.py:2540, 4601, 4625` pass `result_info` through unchanged.
- i18n DE/EN key parity is complete for the marked result-card block; no leftover `tr()` calls for the removed string (`test_i18n_coverage.py` supplied green).
- No existing assertions were weakened to pass: changed assertions reflect the intended three-state contract and generally add exact label, outcome, hint, DE/EN and negative-`✗` checks.
- Documentation and manifest: `docs/features/GH-493.md`, `work-packages.md:142-154`, `handbuch.md:353-368`, `docs/features/README.md:50` and the GH-493 manifest entry (`docs/import-manifest.json:2-20`) accurately describe the implemented behavior; the entry lists exactly the 11 changed/added files, and the four updated program-file hashes/byte counts match the supplied `quick` check.

### Findings
No Critical, High, or Medium findings.

**Minor (optional suggestions, non-blocking):**
1. `tests/browser/test_results_ui.py:121` — comment still says „offenen Kriterien" for `AP-PART`, whereas the new contract calls them „nicht einzeln geprüft"; updating the comment avoids confusion for future maintainers.
2. `bin/web/nova-project-actions.js:650-657` — `criterionStatus()`'s fallback for API responses lacking `status` is sound but not directly covered by a test; not required since the backend always supplies `status`.

### Verification (supplied by coordinator, not re-run)
Red phase: `tests.unit.test_results` FAILED on missing `status`; browser case failed on missing „nicht vollständig belegt"/✗. Green phase: `tests.unit.test_results -v` 57 OK; `tests.unit.test_demo tests.unit.test_i18n_coverage` 41 OK (1 skipped); `tests.browser.test_results_ui -v` 22 OK; `verify.sh quick` 0 (142 manifest files), `package` 0, `full` 0 with `BASELINE-OK` (4746 tests, 118/126 modules, 8 known baseline modules). Not running checks myself is not a finding.

### Residual risks
- Criteria labeled `[x]` still mean „Nachgewiesen" solely from the ticket checkbox value; the visible source note explicitly limits this to automatic checkbox evaluation without per-criterion verification, matching the ticket's chosen option.
- When a `done` ticket has no criteria section at all, `allProven` is vacuously true and a recorded `test` still yields „Nachweis vorhanden" (unchanged from baseline behavior).

Verdict: PASS
