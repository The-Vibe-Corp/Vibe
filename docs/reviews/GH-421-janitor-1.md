# Code-Janitor Report — GH-421

## Mandate conflict (decides section b)

The assignment asks the janitor to *fix* evidenced problems. My developer mandate for this role is strictly read-only: never change code/tests/docs, do not implement fixes even if requested, and return findings to the orchestrator, who decides. I therefore inspected and report only; **no fixes were implemented**. The assignment's hard boundaries (no `tests/`, no `docs/`, no behavior/text/gate changes) independently bar several candidate fixes below.

**Outcome / revision:** Non-blocking findings only; no janitor-required changes. Inspected worktree `vibe-GH-421-wg8mlz2l`, branch `feature/m0p/gh-421`, HEAD = start `e47f08808a6498178c7ee6553f8750c2ef542a0a`, all package changes uncommitted (21 modified + 2 untracked, matching the assignment scope). I read the full touched functions in context: `report()` and the verify branch in `src/vibe/vibe_runner.py`, `RunSummary`, `ERROR_CLASSES`/`clean_error_class` and `session_overview` in `src/vibe/vibe_runs.py`, the helper and all six call sites in `bin/web/nova-evals.js`, `nova-errors.js`, `nova-home.js`, `nova-output.js`, `nova-project.js`, `nova-project-core.js`. Expansion stopped at direct consumers of the changed contract (see c).

## (a) Findings

**JANITOR-421-1 — Minor (follow-up), confirmed, introduced. `src/vibe/vibe_runner.py:4921-4936`**
The new verify-failure branch ignores the return code of `_run_logged(... "mark-blocked" ...)`. If that internal call fails, the ticket stays `in-progress` while report/run-register already claim “check failed, work integrated” — precisely the inconsistency GH-421 targets. The analogous repair path checks the code and warns (`:4230-4252`). Already the independent review's Minor 3 and a documented limitation (`docs/features/GH-421.md:79-81`), so acceptable for this ticket. Smallest action (coder + tester, separate follow-up — it needs a new observable warning and a test case, hence outside the janitor bounds): evaluate the return code like `:4230-4252`.

**JANITOR-421-2 — Low, confirmed, introduced. `src/vibe/vibe_runner.py:3087-3098` vs `:3102-3113`**
The verify-failed report branch duplicates the success branch's per-package formatting verbatim except the prefix (`Arbeit integriert:` vs `Geschlossen:`), including the `pr_url` conditional and the “keine (GitHub nicht aktiv oder kein origin)” wording. Concrete cost: the Branch/Commit/Merge-Request suffix and its no-PR variant are now defined twice; a future wording/format change in one branch silently diverges between success and verify-failed reports. Smallest action (orchestrator/coder decision, behavior-preserving if the exact strings and the zero-closed-packages behavior at `:3080` are kept): format the suffix once and only vary the prefix. Focused validation: existing `IntegrationVerificationTest` placeholder + success cases.

**JANITOR-421-3 — Low (formatting), confirmed, introduced. `tests/unit/test_sessions_api.py:231-239`**
The refactored `command = [...]` keeps the old nested-call indentation: contents at 16 spaces and closing bracket at 12 under an 8-space assignment. This obscures the block boundary on the exact lines the diff rewrote. Smallest action (tester-owned; janitor must not touch `tests/`): reindent contents to 12 / closing to 8. No behavior impact.

**Pre-existing note (not a GH-421 finding) — Info, confirmed, pre-existing.**
Scoped `ruff check --no-cache` on the seven changed test files reports 6 errors (`runner_support.py:9` F401; `test_error_keys_backend.py:39` I001; `test_runner_package_gates.py:17` I001, `:510-512` E402). The baseline scratch copy at the same start revision produces the identical 6, and none sits on a changed line; the verify gate runs neither ruff nor black (`scripts/verify_engine.py` has no lint step). Recorded for origin honesty only; no GH-421 action.

Not flagged, checked and found acceptable: the helper's home in `nova-evals.js:28` despite earlier-loaded consumers — those consumers already depended unguarded on `NV_EVAL_STATE_LABELS` from the same module, and `nova-boot.js` loads last (`index.html:91-92`) before first render; only the session line (`nova-project.js:437`) gains a genuinely new dependency of the same kind. The inconsistent `error_class` coercion at call sites (`nova-project-core.js:370`, `nova-project.js:437` pass raw values, others pre-wrapped in `String(...)`) is harmless because the helper coerces at `nova-evals.js:30`; no concrete maintenance cost. Remaining direct `NV_EVAL_STATE_LABELS` uses (initial “stopped” pills, normalization guards, subagent labels `nova-output.js:501-506`) are not failed-run pills and are correctly unchanged.

## (b) Changes made

**None.** „Keine Änderungen“ — but *not* because no problems were evidenced (JANITOR-421-1…3 above): the read-only developer mandate overrides the assignment's fix instruction, and the assignment's own bounds bar the fixes for JANITOR-421-1 (new text/behavior) and JANITOR-421-3 (`tests/`). Worktree verified unchanged after inspection (23 porcelain entries before and after; diff stat identical). No commits, no temporary artifacts.

## (c) Deliberately not touched, and why

- JANITOR-421-1/-2/-3 fixes: mandate conflict and bounds above; handed to the orchestrator.
- Zero-closed-packages verify header (`vibe_runner.py:3080-3086` always prints “— Arbeit integriert.”): documented limitation (`GH-421.md:82-85`); changing it alters locked text/behavior.
- JS helper location and coercion inconsistencies, and the `Prüfung fehlgeschlagen` dictionary entries in `nova-errors.js:321,367` (no producer in that file; identical mapping registered in `nova-evals.js:1062,1126`): moving/consolidating is scope expansion or unverified against file-local i18n parity tests — see gaps.
- B2/#358 barrier and exact DE/EN strings: verified intact (`finalize_verified_packages` still only on `verify_rc == 0`, `:4889-4911`); untouchable per bounds.
- Consumer expansion stopped after: bell rows (`nova-core-shell.js:483-492`, dynamic `NV.ERROR_HELP[cls]` lookup picks up `verify`), `_package_classify_retry` (`vibe_runner.py:4620-4626`, dynamic `ERROR_CLASSES`), run-state/runs pass-through, and the runtime-overridden fallback tuple in `tests/unit/test_runner_package_phases.py:2590-2595`. No stale hard-coded class lists found in production code; no full-project scan performed.

## Checks and gaps

| Check | Scope | Status |
|---|---|---|
| `git status` / `git diff e47f088` | whole package | passed (scope matches assignment) |
| `ruff check --no-cache` | `vibe_runs.py`, `vibe_runner.py` | passed |
| `ruff check --no-cache` | 7 changed test files | failed, 6 errors = baseline-identical (pre-existing) |
| `git diff --check e47f088` | 8 production files | passed |
| `python3 -m unittest tests.unit.test_runner_package_gates.IntegrationVerificationTest tests.unit.test_error_keys_backend tests.unit.test_error_i18n tests.unit.test_run_state_display` | — | **not run**: assignment requires it only after janitor changes, and none were made; supplied evidence (197 + 40 tests green, quick gate green; `GH-421.md:100-104`) is quoted, not reproduced |
| `bash scripts/verify.sh quick` | not run by janitor; supplied green only |

Gaps: no independently executed tests (no finding depends on execution; all are static code facts); black is not installed, so JANITOR-421-3 rests on static indentation against `pyproject.toml:38-41` config, not formatter output; whether the `nova-errors.js:321,367` entries are required by file-local i18n coverage tests was not verified. Persistence: no Trilium record was designated and writing to `docs/reviews/` is barred by the assignment, so this complete record is returned to the orchestrator for saving (suggested: `docs/reviews/GH-421-janitor-1.md`) per platform instructions; no repository file was written by the janitor.

Verdict: PASS