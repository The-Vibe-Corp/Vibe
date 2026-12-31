# Independent Review — GH-423 (round 2)

## Summary and scope

- **Reviewed revision / change set:** worktree `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-423-amdhoha_`, branch `feature/m0p/gh-423`, starting commit `28e6d81`. Inspected the working-tree change set via `git status --short`, `git diff`, and file reads: 15 modified files plus untracked `docs/features/GH-423.md` and `docs/reviews/GH-423-review-1.md`. All are listed in the GH-423 `docs/import-manifest.json` entry.
- **Round-2 follow-up inspected:** commit-failure cleanup tests, `bin/web/nova-chat.js` preselection change and tests, negative `default_option` validation tests, manifest delta, and potential chat-card regressions.
- **Finding counts:** Blocking (Critical/High/Medium) **0**; Minor optional suggestions **1**.
- **Verdict:** All round-1 criteria remain supported, and the three follow-up items are resolved without regression.

## Follow-up verification

| Item | Status | Implementation and evidence |
|---|---|---|
| 1. Commit-failure cleanup tests and unborn-repository behavior | PASS | `tests/unit/test_project_guide.py:567-628` adds `test_commit_failure_after_add_unstages_created_documents` and `test_commit_failure_after_add_in_unborn_repository_unstages_created_documents`. Both make `git add` succeed and only the commit fail via an executable `.git/hooks/pre-commit`. They assert the files remain present, `git status --porcelain` reports `?? README.md` and `?? SPEC.md`, and `git diff --cached --name-only` is empty. The normal case also asserts HEAD is unchanged; the unborn case asserts `HEAD` does not resolve. These assertions genuinely guard the cleanup branch and would fail if `git reset --quiet -- <paths>` left entries staged. Supplied test evidence reports all 179 tests green on Git 2.56.1, so the earlier concern that reset fails on an unborn branch does not reproduce in this environment; no fallback is required in this environment. |
| 2. Chat card preselection | PASS | `bin/web/nova-chat.js:643-660` validates `default_option` as a non-negative in-range integer and, for that option only, applies `nv-primary`, `data-nv-default-option`, and `aria-current="true"`. Labels, option order, and the 0-based `{option: index}` click payload are unchanged. `tests/unit/test_questions.py:810-925` (`ChatQuestionCardDefaultOptionTest`) uses the shared DOM harness and verifies markers for indices `2` and `0`, absence of markers when no default exists, and the sent option index. The existing widget tests remain intact; the harness extraction did not weaken their assertions. |
| 3. Negative `default_option` validation tests | PASS | `tests/unit/test_questions.py:186-233` covers rejection in `create()` for booleans, floats, strings, negatives, out-of-range values, and no-options records, and verifies no files are written. `test_manipulated_default_option_is_rejected_and_skipped` verifies `load()` raises `ValueError` for invalid stored values and `open_questions()` skips them while retaining the valid question. The validation implementation in `src/vibe/vibe_questions.py:131-137` and `221-228` matches these cases. |
| Manifest delta | PASS | `docs/import-manifest.json:2-25` now includes `bin/web/nova-chat.js` and `docs/reviews/GH-423-review-1.md`; hashes/byte counts for changed program files were refreshed. The supplied `python3 scripts/check-import-manifest.py` result is `OK: 141 Dateien`; I could not rerun the checker myself because shell execution was denied for that invocation. |
| Regression and i18n check | PASS | `git diff -- bin/web/nova-chat.js` adds only the default-option marker logic; no strings, labels, option ordering, or click payload fields changed, so existing chat tests and UI-language expectations are unaffected. `node --check` on `nova-chat.js` and `nova-widgets.js` was reported at exit 0. |

## Acceptance criteria status

- **Part A (assistant commit):** All criteria remain implemented as reviewed in round 1 (`src/vibe/vibe_guide.py:272-295`, `apply()` line 490, `draft_apply()` delegation); the new tests strengthen the commit-failure and unborn-repository coverage.
- **Part B (plain-language finding, preselection, question field):** All criteria remain implemented (`src/vibe/vibe_packages.py`, `src/vibe/vibe_questions.py`, `bin/web/nova-widgets.js`); the chat-card gap noted in round 1 is now closed in `bin/web/nova-chat.js` with matching tests.
- **Documentation/manifest:** Manifest and feature-doc updates align with the change; only the optional documentation note below remains.

## Findings

### Required fixes

None.

### Optional suggestion

1. **Minor — `docs/features/GH-423.md` does not list the chat-card follow-up.**
   Location: `docs/features/GH-423.md:31-33`; also `docs/features/F22.md:77` describes the default marking as a dashboard-card behavior only.
   Consequence: The code change is accurately recorded in the manifest entry and tests, but the feature's "What changed" summary still mentions only `bin/web/nova-widgets.js`; a maintainer reading the feature doc would not learn that `chatQuestionCard()` now also marks `default_option`. This is non-blocking because the behavior is documented in the manifest change log and tests.
   Recommendation: Optionally add one sentence for `bin/web/nova-chat.js` to the GH-423 feature doc (and/or the support-chat documentation).

## Verification evidence assessment and limits

- **Supplied evidence (not independently reproduced by me):** final `bash scripts/verify.sh quick` reported exit 0 with manifest OK (141), syntax OK, and no secrets; `python3 -m unittest tests.unit.test_project_guide tests.unit.test_preflight tests.unit.test_questions -q` reported `Ran 179 tests, OK (skipped=2)`; `node --check` on both JS files reported 0; earlier pre-implementation red runs were reported.
- **My inspection:** I inspected the production diff, added tests and assertions, chat-card harness, documentation delta, and manifest entry. The new tests exercise the intended cleanup, validation, and UI behavior rather than merely asserting superficial existence.
- **Limit:** shell execution was available for some `git` inspection commands but denied for test/check commands, so I did not independently run the test suites, `node --check`, or `check-import-manifest.py`; those results are attributed to the supplied evidence. Once this report is saved as `docs/reviews/GH-423-review-2.md`, the coordinator adds it to the GH-423 manifest `dateien` list alongside `GH-423-review-1.md` to keep the change log complete.

Verdict: PASS
