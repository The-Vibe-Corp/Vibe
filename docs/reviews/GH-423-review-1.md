# Independent Review — GH-423 (round 1)

## Summary and scope

- **Reviewed revision / change set:** worktree `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-423-amdhoha_`, branch `feature/m0p/gh-423`, starting commit `28e6d81`.
- **Scope inspected:** the complete GH-423 entry in `docs/import-manifest.json` (lines 1–24) and its changed files: `src/vibe/vibe_guide.py`, `src/vibe/vibe_packages.py`, `src/vibe/vibe_questions.py`, `bin/web/nova-widgets.js`, the updated tests in `tests/unit/test_project_guide.py`, `tests/unit/test_preflight.py`, `tests/unit/test_questions.py`, and the documentation updates in `docs/features/F9.md`, `F16.md`, `F22.md`, `README.md`, `current/projects.md`, `current/runner.md`, `GH-423.md`. Baseline snapshots were used to confirm previously existing behavior and test expectations.
- **Finding counts:** Critical/Blocker **0**, High/Major **0**, Medium **0**, Minor **3**, Nit **0**.
- **Verdict:** All required criteria are implemented and supported; only non-blocking Minor suggestions remain.

## Acceptance criteria and evidence

| Criterion | Status | Implementation and evidence |
|---|---|---|
| A1. `apply()` commits only newly created root `README.md`/`SPEC.md` with exact message and subset list | PASS | `src/vibe/vibe_guide.py:279-295` filters to the two root names; `apply()` line 490 passes created files; exact message at line 289. Tests: `tests/unit/test_project_guide.py:391-465` assert exact message and committed file list for both docs, README-only, and SPEC-only cases. |
| A2. Pre-existing, dirty, staged, nested, or other files are never committed | PASS | Exact literals and `-- <docs>` pathspec in `git add`/`git commit` (`vibe_guide.py:285-291`). Tests: `tests/unit/test_project_guide.py:411-525` verify pre-existing docs, unrelated staged/dirty files, and untracked `AGENTS.md` are excluded. |
| A3. Commit only in an existing Git repository; non-fatal when missing/failing; no repository is created | PASS | `git rev-parse --show-toplevel` plus realpath root check at `vibe_guide.py:282-284`; non-fatal returns at lines 284/287. Tests: `tests/unit/test_project_guide.py:547-579` cover add failure and non-Git project without creating `.git`. |
| A4. Unstage staged paths when commit fails after add | PASS (normal repositories; Minor edge see Finding 1) | `src/vibe/vibe_guide.py:291-295` runs `git reset --quiet -- docs` on commit failure. The cleanup branch itself is not exercised by the supplied test (see Minor 1). |
| A5. `draft_apply()` commits newly created documents, not the draft | PASS | `draft_apply()` delegates to `apply()` at `src/vibe/vibe_guide.py:828-832`; test `tests/unit/test_project_guide.py:527-545` asserts the commit contains `README.md`/`SPEC.md`, not `.vibe/guide/umfang.md`, and the draft is removed. |
| B1. Dirty-tree finding is plain language in DE and EN without porcelain codes | PASS | `_dirty_entries()`/`_dirty_finding()` at `src/vibe/vibe_packages.py:249-299`; generic wording at lines 296-299. Tests: `tests/unit/test_preflight.py:305-328` assert DE/EN phrases and no status codes, including path listing. |
| B2. Assistant wording only for untracked root `README.md`/`SPEC.md`, singular/plural correct, nested/mixed generic | PASS | `src/vibe/vibe_packages.py:265-295` requires `status == "??"`, exact root names, and no other paths. Tests: `tests/unit/test_preflight.py:330-394` cover two files, each singular file, mixed set, and nested `docs/README.md`. |
| B3. Optional validated `default_option` (0-based), round-trips through store/API, backward compatible | PASS | `src/vibe/vibe_questions.py:114-155` stores and validates on create; lines 186-233 default/validate on load (`setdefault` line 202, validation lines 221-228); `vibe_web.py:2223-2225` lists raw records. Tests: `test_questions.py:167-183` store/optional, `872-893` API round-trip and answer; legacy records without the field are exercised by browser fixtures (`test_questions_ui.py:62-79`). |
| B4. `assist_preflight` sets `default_option` to `ASSIST_AGENT_OPTION` (2) only when dirty tree is sole preflight finding; options/labels unchanged | PASS | `ASSIST_AGENT_OPTION = 2` at `src/vibe/vibe_packages.py:97`; `_preflight_check` returns `dirty_finding and len(errors) == 1` at line 965; `assist_preflight` sets the value at lines 1137-1169 and refreshes after retry at lines 1237-1245. Tests: `tests/unit/test_preflight.py:2115-2147` assert value 2 when sole finding, `None` with an additional finding, and unchanged `ASSIST_OPTIONS`. |
| B5. Question card visibly pre-marks default; answering sends its index | PASS for shared dashboard card; Minor gap in chat card (Finding 2) | `bin/web/nova-widgets.js:578-593` applies `nv-primary`, `data-nv-default-option`, `aria-current="true"`, while click sends 0-based `index`. Tests: `tests/unit/test_questions.py:436-739` execute the node harness and assert visible marker and sent option index; default absent leaves no marker. |
| B6. Documentation and manifest are consistent with the change | PASS | Read `docs/features/GH-423.md`, F9 lines 176–190, F16 lines 118–121/196–199, F22 lines 60–79, `current/projects.md:102-111`, `current/runner.md:9-23`, and manifest entry lines 1–24. The doc statement about resetting staged paths on commit failure shares the Minor 1 edge limitation. |

## Findings

### Required fixes (Critical / High / Medium or Blocker / Major)

None.

### Optional suggestions (Minor)

1. **Minor — Cleanup after commit-after-add failure is untested and incomplete on an unborn repository.**
   Location: `src/vibe/vibe_guide.py:291-295`; `tests/unit/test_project_guide.py:547-565`.
   Evidence: `_commit_created_documents()` calls `git reset --quiet -- <docs>` after a failed commit, but the test named `test_commit_failure_keeps_apply_successful_and_files_written` only makes `git add` fail by creating `index.lock`, so the reset branch is never exercised. In a repository with no `HEAD`, `git reset -- <paths>` fails, leaving newly added docs staged if the commit fails after add. The assistant still returns successfully and the preflight remains the safety net, so this is non-fatal, but it contradicts the stated cleanup behavior in that edge.
   Recommendation: cover a commit-after-add failure in a test (e.g. make `git add` succeed while the commit fails) and, on reset failure/non-HEAD repositories, fall back to unstaging the newly created paths (for example `git rm --cached -q -- <docs>` for paths that were newly created).

2. **Minor — Chat question card does not visibly pre-mark `default_option`.**
   Location: `bin/web/nova-chat.js:634-652`, compared with `bin/web/nova-widgets.js:578-593`.
   Evidence: `chatRefreshQuestions()` renders open questions from `/api/questions` in the chat panel, including the preflight assist question, via `chatQuestionCard()`. That card creates every option as `nv-btn nv-ghost` and does not apply the default-option markers or `aria-current`. The shared `NV.questionCard` used in the inbox/activity does pre-mark it. Clicking options in chat still sends the correct 0-based index, so this is a consistency/visibility gap rather than a data or action defect.
   Recommendation: mirror the `default_option` marking in `chatQuestionCard`, or explicitly document that the chat surface does not show the preselection hint.

3. **Minor — Negative validation cases for `default_option` lack direct tests.**
   Location: `src/vibe/vibe_questions.py:131-137` and `221-228`; `tests/unit/test_questions.py:167-183`.
   Evidence: create/load correctly reject booleans, non-integers, out-of-range indices, and indices with no options, but the tests cover only valid storage, omission, and API round-trip. A future regression in validation would not be caught by the current test set.
   Recommendation: add invalid-value cases (bool, float/string, negative, `>= len(options)`, and a manipulated record) to the existing question validation suite.

## Verification evidence assessment

- **Supplied evidence (not independently reproduced by me):** the orchestrator/tester reported `bash scripts/verify.sh quick` exiting 0 with `OK` (manifest 141 files, syntax OK, no secrets), the GH-423 test set at 69 tests OK, `node --check` OK, wider relevant suites OK, and 20 tests observed red before implementation.
- **My own inspection:** I read the changed production code, added/updated tests, documentation, manifest entry, and relevant baseline snapshots. The tests exercise the intended behavior with meaningful assertions (exact commit message/file lists, exclusion of staged/unrelated files, non-Git behavior, DE/EN plain wording, singular/plural assistant wording, `default_option` value and absence, visible card marker, and sent index) and were not weakened.
- **Limits:** shell execution was denied for this review, so I could not run `git diff`/`git status`, execute tests, or recompute manifest hashes independently. The change-set scope was established from the manifest entry, direct file inspection, and baseline comparisons rather than a live diff. `docs/reviews/GH-423-review-2.md` (if issued) is created by the coordinator from the follow-up report.
- **Coordinator note:** the three Minor suggestions were accepted for a focused follow-up round (chat-card preselection marker, commit-failure cleanup fallback + test, negative `default_option` validation tests).

Verdict: PASS
