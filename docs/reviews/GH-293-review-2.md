# Focused Re-Review — GH-293 (round 2)

### Summary

The single Medium finding from round 1 is fully resolved. No new functional, security, or i18n defects were introduced by the follow-up changes. One stale documentation detail remains as a non-blocking suggestion.

### Medium finding: resolution verified

**Location:** `bin/web/nova-project-actions.js:612-628` (`drawCriteria`), `bin/web/i18n.js:120-121,166-167`.

The outcome is now derived from evidence rather than state alone:
- `blocked` → "blockiert – nicht erledigt" (highest priority, so a blocked ticket can never be reported as evidenced).
- missing `test` → `nicht belegt` / "not evidenced".
- any criterion with `checked !== true` → `nicht vollständig belegt` / "not fully evidenced".
- `done` + command + all criteria checked → "Nachweis vorhanden" / "Evidence available".
- otherwise → "offen" / "open".

Both new German source keys have matching EN entries with no placeholders, inside the GH-293 marked block, so the DE/EN parity and placeholder test still applies. The supplied `test_i18n_coverage` run (5 tests OK) is consistent with that.

**Verification evidence:** `tests/browser/test_results_ui.py` now contains 13 tests; `EvidenceOutcomeTest` (lines 547-625) adds `AP-NOEV` (done, all `[x]`, no `test`), `AP-PART` (done, `test`, one `[ ]` and one plain bullet) and `AP-FULL` (done, `test`, all `[x]`), asserting DE and EN text plus the absence of the success claim in the two negative cases. Fixtures at lines 75-118 match those scenarios. Existing assertions were not weakened: `test_criteria_show_checks_crosses_and_evidence` still checks ✓/✗ markers, the command and an evidence label ("belegt" still matches the new wording). Supplied evidence: 13 browser tests OK; `docs/features/GH-293.md:101-105` records them.

### Check for new problems

- **Polling (`nvpResultUsable`, lines 418-425, 482-503):** correctly rejects empty/unusable 200 responses, retains the last valid `state.result`, and only stops on a draft or a usable "agent finished" response. No regression to the initial load path (lines 762-778) or to HTTP-error handling.
- **`kind` parameter removal:** signature at line 427 and sole call site at line 874 both updated; no other callers.
- **Backend F9 helpers:** deliberately left duplicated as permitted in round 1 and required by the ticket's "F9-Muster"; not a new finding.
- Change set (`git status`/`--stat`) matches round 1 plus the round-1 review file and the four added lines in `i18n.js`; no unrelated files changed. Supplied `quick` exit 0 and `full` exit 0 (`tests=3707 failed_modules=8 baseline_ok=1`) cover the manifest and full-suite gates.

### Optional suggestions (non-blocking)

1. The Trilium page (`9vCcW6VJQjv1`) still states "10 Tests" for `tests/browser/test_results_ui.py` and does not mention the evidence-outcome refinement; repository doc `docs/features/GH-293.md` is already updated. Syncing the Trilium *Nachweis* section to 13 tests would keep the two documentation targets consistent.

### Review limits

Test results are supplied evidence, not re-executed by me. I verified the fix, translations, fixtures, call sites and documentation by direct read-only inspection of the current worktree.

Verdict: PASS
