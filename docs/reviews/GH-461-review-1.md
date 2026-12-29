## Review Report — GH-461 (round 1)

**Worktree:** `/var/log/custom/vibe-dev/worktrees/vibe-GH-461-2dp00x7d`, branch `feature/korbat/gh-461`, start commit `a5de4fd`. I inspected the complete uncommitted change set: 5 modified `src/vibe` modules, `bin/web/nova-project.js`, 6 test files (5 unit + 1 browser), 4 living-doc files plus the feature index, `docs/import-manifest.json`, and the untracked `docs/features/GH-461.md`. `SPEC.md`, `AGENTS.md`, and the ticket show no conflict; `TICKET-GH-461.json` was not touched.

### Satisfied acceptance criteria

**AC1 — Commit hash/relative time never truncated; long messages end with `…`.**
- Backend: `git_info()` now returns `(branch, dirty, {hash, message, relative})` from one `%h%x1f%s%x1f%cr` call; the `last[:70]` truncation is gone and the timeout still reaches all three `git_run` calls (`src/vibe/vibe_git.py:78-137`). `format_commit()` joins present parts without empty parentheses.
- All three consumers were updated consistently (`vibe_cli.py` list/status via `format_commit`, `vibe_services.project_row` exposes `last_commit` + formatted `last`, `nova-project.js` renders from `last_commit`). The JS truncator caps the visible message at 60 chars including `…`, cuts at a word boundary, and keeps the full message in the `title`; the empty payload renders the localized key (`Kein Commit vorhanden` → `No commit available`, verified present in `bin/web/i18n-en-2.js:410` and `i18n-de-2.js:504`). I confirmed `_get_project`/`_get_projects` both route through `project_row`, so `last_commit` always reaches the overview, and `data.last` is only a legacy fallback.
- Evidence: unit coverage at all three layers plus the browser case. The browser assertions (hash and relative full, `…` present, displayed message ≤ 60 chars, full message in `title`) directly exercise the AC. Test results are **supplied**; I verified their assertions in the diff and found no weakened checks.

**AC2 — New summary draft has no empty `UNBEKANNT` debug lines and answers what changed / what can be checked.**
- `_result_agent_facts()` (`vibe_web.py:1360-1390`) now omits empty, whitespace-only, and `UNBEKANNT` values (consistent with `_result_changes_text`/`_result_criteria_text`, which return exactly `UNBEKANNT`); `agent_prompt()` (`vibe_results.py`) filters facts defensively and adds explicit PO-oriented task blocks in German and English (business changes, acceptance-criteria status, open points / concrete check items) while keeping the anti-invention, data-not-instructions, and `UNBEKANNT`-for-unsupported-single-claims rules. If all facts are filtered, the prompt degrades to "(keine weiteren Fakten übergeben)" rather than placeholder rows.
- Evidence: `AgentFactsTest` (three cases) and `StartAgentTest` prompt-pattern cases assert the required wording per language, absence of empty/placeholder fact lines, and retention of the safety rules. The draft text itself is model-dependent; this limitation is documented in `docs/features/GH-461.md`. Acceptable.

**AC3 — Unit tests cover commit formatting and the summary template.** `CommitFormattingTest`, `GitInfoCommitFieldsTest` (real temp-repo fixture, >70-char message, exact hash/relative comparison), `CommitOutputTest` (CLI), `project_row` cases, and the two `StartAgentTest` prompt cases. Criterion met.

### Test quality and non-weakening
The `set(results)` → list-based uniqueness change in the parallel-snapshot test is a required adaptation (dicts in tuples are unhashable), not a weakening — the assertion meaning is preserved. The `GitMetadataStatusLanguageTest` rework keeps the language contract (English shows a localized no-commit status, never `(noch kein Commit)`) and now exercises the new structured flow. `GitInfoTimeoutTest` moved from a fake success log to the failure path; the success path is now covered more strongly by the real-repo fixture. I found no removed assertion for the old truncated behavior. Adaptation of test stubs to the new tuple shape is consistent.

### Full-gate evidence
`bash scripts/verify.sh full` returned **exit 7** (4643 tests, 117/126 modules OK, 9 failed; verifier: "Neue Regressionen gegenüber der Baseline"). The observed result is neither green nor `BASELINE-OK`. The tester supplied reproduction of all 9 failing modules on the unchanged scratch baseline (except the two `.git`-less modules, compared by unchanged findings). I statically corroborated the two most plausible package-caused candidates: the new `vibe_services → vibe_git` import edge creates **no cycle** (vibe_git's transitive closure never reaches `vibe_services`/`vibe_tmux`/`vibe_cli`), and no `/api/verify` route was added in this change set; the remaining failing modules (`test_github_runner`, `test_release`, `test_repository_hygiene`, `test_runner_package_gates`, `test_code_quality` FIXME in untouched `vibe_packages.py`, `test_core_cleanup` ruff-format count, `ToastLanguageTest.setUpClass`) touch only code outside this diff. All GH-461-related modules passed in the full run. No baseline file was changed and `--write-baseline` was not used. Given the pre-existing character and the orchestrator-owned baseline process, I do not treat this as a package defect, but the gate itself remains red as documented ("a listed issue does not waive a failing gate"); runner gates are separate.

### Material evidence gaps
- The focused green runs, static checks, `quick` (exit 0), and the browser cases are **supplied results**, not independently rerun by me; I verified them against the diff and found them plausible and consistent.
- No red-run transcripts were supplied beyond the summary; the red reasons listed match the missing behaviors in the diff.

### Minor suggestions (non-blocking)
1. **`docs/known-issues.md`** — the 9 pre-existing full-gate signatures for this environment are only documented in `docs/features/GH-461.md`. Consider consolidating them into a known-issues entry (with the baseline-reproduction evidence) so future reviewers do not have to re-derive that they are not package regressions. Suggestion only.
2. **`docs/import-manifest.json`** — the GH-461 record lists `docs/reviews/GH-461-review-1.md`, which does not exist yet (no checker validates `aenderungen`). This matches the anticipated post-review flow; just ensure the review report is saved under exactly that path. Suggestion only.
3. **`src/vibe/vibe_web.py:1365`** — `_result_fact_text` matches `UNBEKANNT` case-sensitively while `vibe_results._fact_text` uses `text.upper()`. Harmless today since the constant is fixed-case; the double filter is defensible. Suggestion only.

All three acceptance criteria are supported by implementation and (supplied) test evidence; the change set was fully inspected; no Critical or High defect and no unmet criterion was found.

Verdict: PASS
