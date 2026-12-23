# Independent Review — GH-421

## Scope and inputs

Read-only review of the uncommitted GH-421 package in `vibe-GH-421-wg8mlz2l` (branch `feature/m0p/gh-421`, start `e47f088`). I read the full changed regions of all eight production files and compared them against the start-state copy in `<worktree>-baseline`, read all seven changed test files (and their baseline versions), and checked the documentation and `docs/import-manifest.json` entries. I did not modify anything.

## Acceptance spectrum A1–A8

| # | Status | Evidence |
|---|---|---|
| A1 | PASS | `src/vibe/vibe_runs.py:108` puts `verify` last in the Python tuple; `bin/web/nova-errors.js:11-13` puts it last in the JS array. The verify branch keeps state `failed` and the original exit code: `src/vibe/vibe_runner.py:4943-4955`. `error_detail` has exactly the required shape and the 300-character cap: `:4938-4941`. |
| A2 | PASS | Every `closed_states` entry is marked through `mark-blocked` with the exact required reason and recorded in the report: `src/vibe/vibe_runner.py:4916-4936`. Ticket is `blocked`, not `done`, and the worktree survives (no `finalize_verified_packages` call on this path); pinned by `tests/unit/test_runner_package_gates.py:365-391, 393-458`. |
| A3 | PASS | `src/vibe/vibe_runner.py:3080-3098` prints the required header, `Arbeit integriert: …` package lines, no `Geschlossen:` line; other paths (`:3099-3113`) are byte-equivalent to the baseline report. `Offen: keine` follows from the blocked tickets plus the blocked-id filter (`:3068-3078`). |
| A4 | PASS | The old "Noch Lücken …" line is gone (no match in the worktree) and replaced by the exact required text at `src/vibe/vibe_runner.py:4950-4954`; asserted at `tests/unit/test_runner_package_gates.py:433-437`. |
| A5 | PASS | Single named helper `NV.runStateLabel` in `bin/web/nova-evals.js:28-34`, used at the hero pill (`bin/web/nova-project.js:314`), hero poll (`nova-project-core.js:369-371`), output pill (`nova-output.js:431`), eval badge (`nova-evals.js:210`), session line (`nova-project.js:437`) and home cards (`nova-home.js:134`). Server labels stay raw: `src/vibe/vibe_runs.py:1905-1926` does not touch `SESSION_STATES`; `session_overview` adds `error_class` additively. |
| A6 | PASS | `bin/web/nova-errors.js:52-57` with target `#/project/{{name}}/output`; DE/EN strings at `:315-321` and `:361-367`. |
| A7 | PASS | Ticket state is written as `blocked` before the report, so the overview counters/badge derive from the same state as the output. |
| A8 | PASS | `select_package`/`mark_start` are untouched (`src/vibe/vibe_packages.py` is not in the package). The resume fixture proves the blocked ticket is only re-selected through `--prefer` and closes on a passing verification: `tests/unit/test_runner_package_gates.py:460-503`. |

## B2/#358 barrier and worktree retention

Unchanged. `finish_closed_package` still defers the ticket write and cleanup (`src/vibe/vibe_runner.py:2980-2998`), finalization still runs only on `verify_rc == 0` (`:4889-4911`), and the failure branch marks tickets `blocked` without ever writing `done`. Both failure tests assert the worktree is preserved. The baseline test expectation was tightened from "maybe open/in-progress/waiting-merge" (`*baseline* tests/unit/test_runner_package_gates.py:358-382`) to exactly `blocked`, not weakened.

## Findings

**Blocker: none.**

**Minor**

1. `tests/unit/test_error_keys_backend.py:80-88` pins the Python error-class list only as a set with length 7; the required "verify is the last element" order is not asserted anywhere for Python (the JS order is pinned at `tests/unit/test_error_i18n.py:171-172`). The code satisfies A1 (`src/vibe/vibe_runs.py:108`), but the Python order is unprotected. Relatedly, `docs/features/GH-421.md:46-47` says "the Python and JS class lists are order-sensitive in the i18n tests" — that is true only for the JS list.
2. `tests/unit/test_run_state_display.py:258-308` covers the helper usages in `nova-output.js`, `nova-evals.js` and `nova-project.js`, but not the A5 sites `bin/web/nova-home.js:134` and `nova-project-core.js:369` (hero poll). A regression there would not be caught. The hero-pill usage in `nova-project.js` is only counted (`>= 2` occurrences, `:299-308`), not checked inside the pill function.
3. `src/vibe/vibe_runner.py:4921-4935` ignores the return code of `mark-blocked`. If that internal call fails, the ticket stays `in-progress` while report/run already claim "check failed, work integrated" — the exact inconsistency this ticket targets. The analogous repair path warns on failure (`:4231-4252`). It is documented as a follow-up (`docs/features/GH-421.md:78-80`), so acceptable for this ticket.
4. `docs/features/GH-294.md:82-84` still says "Six UI codes, no new runner classes" and lists the runner vocabulary without `verify`, contradicting the updated `:60-62`.
5. `docs/features/GH-421.md:81-82`: "the report contains only the header line" is imprecise. `report()` (`src/vibe/vibe_runner.py:3114-3130`) always appends `Blockiert:`, `Wartet auf Merge:`, `Offen:` and `Integrationsbranch:`; only the package lines are missing.

**Observation**

6. `tests/unit/test_error_i18n.py:240-252` checks the A6 target only as "starts with `#/`"; the exact `#/project/{{name}}/output` is implemented (`bin/web/nova-errors.js:55`) but not pinned.
7. `tests/unit/test_sessions_registry.py:450-465` and `tests/unit/test_sessions_api.py:412-427` prove the additive field and unchanged raw labels with `quota`, not `verify`; a verify-specific server-side relabel would not be caught.
8. No test covers the documented "verify failed with no closed packages" edge case (`docs/features/GH-421.md:81-82`).
9. `src/vibe/vibe_runner.py:4938-4941`: with an empty `verify_output` the detail ends after the colon; cosmetic only.

## Requested non-blocker assessment

- *`mark-blocked` return value ignored*: acceptable for this ticket (reasoning in Minor 3), but worth fixing in a follow-up for exactly the failure mode the ticket describes.
- *Report without closed packages only header*: acceptable behavior (the run still fails with `verify` and the original exit); the documentation wording should be corrected (Minor 5).

## Actual verification status

- Static review only: I could not execute tests or `bash scripts/verify.sh quick` in this session (no shell/execution tool is available to this subagent). The green results (197 tests across 45+135+17, quick exit 0 with "141 Dateien stimmen mit docs/import-manifest.json überein") are orchestrator/tester-supplied evidence, not independently reproduced by me.
- I confirmed `tests/verify-baseline.json` is byte-identical to the start-state copy (no baseline weakening).
- I confirmed the manifest byte/hash entries for all eight changed program files differ from the start-state entries (they were refreshed) and that the GH-421 changelog entry lists exactly the 22 changed files. I could not recompute SHA-256 to confirm the values match the current contents; the reported quick run's manifest check is the evidence there.
- No secrets or temporary artifacts in the changed content; `__pycache__`/`.pyc` is gitignored.
- All checks and limitations are stated honestly in `docs/features/GH-421.md`; the only documentation inaccuracies are the ones listed above.

Verdict: PASS