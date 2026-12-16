# Review Report — GH-360 (round 1)

## Summary

Independent review of the uncommitted GH-360 change set in worktree `vibe-GH-360-0qd136zp`. The implementation delivers all seven acceptance criteria: UI configuration is conditional on `GITHUB_ENABLED=1`, prefilled and overridable, with atomic validated persistence and correct runtime effect on branch naming and merge commits. No Critical, High, or Medium findings. Three Minor suggestions and one documentation note are optional and do not block.

Finding counts: Critical 0 / High 0 / Medium 0 / Minor 3 (+1 doc note).

## Scope and change set reviewed

- Branch `feature/m0p/gh-360`; base/starting commit `e85bac536ab2eafceb1cf7c614fddfc156d17831`. All 13 paths uncommitted; reviewed via `git diff` plus a full read of the new file. No push/PR/merge/ruleset changes present (A7).
- Production: `src/vibe/vibe_packages.py`, `src/vibe/vibe_github.py`, `src/vibe/vibe_web.py`, `bin/web/nova-project-status.js`.
- Tests (appended classes only): `tests/unit/test_github.py`, `tests/unit/test_github_runner.py`, `tests/unit/test_worktrees.py`, `tests/browser/test_project_ui.py`.
- Docs/evidence: `docs/features/GH-360.md` (new), `docs/features/B16.md`, `docs/features/current/github.md`, `docs/features/current/runner.md`, `docs/import-manifest.json`.
- Read project rules (`AGENTS.md`, `docs/AGENTS.md` as relevant), `TICKET-GH-360.json`, `docs/verification-baselines.md`, and `tests/verify-baseline.json`.

## Checks and evidence (attribution)

All check results below are **supplied by the tester and verified in this worktree**, not executed by me (read-only reviewer). My own verification was limited to static inspection and `git diff`/`git diff --numstat`.

- Baseline-red (tester): new unit cases failed on untouched start state (missing config keys, wrong owner fallback, POST HTTP 200 instead of 400, `Committer identity unknown`); new browser case failed with missing field — consistent with the new code paths.
- Focused (tester): `python3 -m unittest ...` covering manifest, verify-script, and the four new unit classes → exit 0, 78 tests OK. Count reconciles with the diff: 12 new GH-360 unit cases (8 in `test_github.py`, 1 in `test_github_runner.py`, 3 in `test_worktrees.py`) + 8 manifest + 58 verify-script.
- `bash scripts/verify.sh quick` → exit 0 (137 manifest files match; syntax and secret checks). `python3 scripts/check-import-manifest.py` → exit 0.
- `bash scripts/verify.sh full --tests tests/unit --env head_of_vibe` → exit 0, 4068 tests, `BASELINE-OK` (`baseline_ok=1`), known baseline modules `test_bazzite_starter`, `test_run_autostop`. `tests/verify-baseline.json` confirms a `head_of_vibe` section with both modules.
- My own static checks: `git diff --numstat -- tests/` shows 184/0, 191/0, 72/0, 127/0 insertions/deletions — zero deletions, so existing tests are unchanged (A6).

Verification limit: a bare `full` exits 6 here because runtime `.vibe/project.env` lacks `VERIFY_TESTS`/`VERIFY_ENV`; the flagged invocation supplies equivalent specs through supported CLI overrides against the committed baseline. This is transparently documented in `docs/features/GH-360.md` and does not weaken a gate.

## Acceptance criteria

- **A1 UI fields — PASS.** `nova-project-status.js:637-790`: inputs `package-branch-pattern`, `git-name`, `git-email` inside `identityWrap`, hidden unless `enabled.checked` (`syncIdentityVisibility`, ~659-662), prefilled from `g.package_branch_pattern || 'feature/{owner}/{id}'`, `g.git_name`, `g.git_email`. Prefill sources in `vibe_github.py:read_config` (local git config / `GITHUB_REPO` owner). No hardcoded concrete owner/user/repo in code or UI help text.
- **A2 Backend — PASS.** `vibe_web.py:4124-4207`: new keys written through one `vibe.set_env_values` call at 4204-4205; `vibe_projects.py:245-300` preserves other lines and writes atomically with digest check. No secrets in argv/logs. Tests verify five keys and preservation of unrelated lines.
- **A3 Runtime effect — PASS.** `vibe_packages.py:585-606`: `package_branch_name` now reads `GIT_AUTHOR_NAME` for `{owner}` even with an explicit pattern; `vibe_github.py:1778` adds `_identity_passdown` around `ensure_mergeable`; `git()` copies `os.environ` to the subprocess (`vibe_github.py:668`). Runner `set -a` sourcing unchanged.
- **A4 Validation — PASS.** `vibe_packages.py:541-556` (`validate_branch_pattern`) + `vibe_web.py:4180-4203` (empty/control-char checks, coupled identity, non-empty identity). All validation precedes the single write → no partial write. Ref-pattern warning intentionally omitted (optional per ticket; documented limitation).
- **A5 Docs — PASS.** Root `AGENTS.md` (untracked runtime state) already generalized at line 45; `B16.md`, `current/github.md`, `current/runner.md`, `GH-360.md` describe keys generically.
- **A6 Tests — PASS.** Parameterized owner precedence across multiple users/owners/repos (`test_github.py`), config/status suggestions, standalone merge-identity subprocess with stripped ambient `GIT_*` and devnull git config (`test_github_runner.py`), atomic POST with invalid/half-identity rejection (`test_worktrees.py`), browser visibility/persistence test (`test_project_ui.py`). Zero deletions confirmed; fixture values (`Alice`, `Bob`, `vibe` fallback) are ticket-permitted.
- **A7 Scope — PASS.** Diff contains no push/PR/merge/ruleset/sync changes.

## Explicit focus-area judgements

1. **`validate_branch_pattern` vs `_validate_branch_name` (vibe_packages.py:516-556).** Consistent for normal values: it substitutes literal placeholder words (`owner`/`id`/`slug`), rejects unknown placeholders, leftover braces, empty segments, bad characters, `..`/`.lock`, leading/trailing dashes, and length. Real substitutions are kebab-case, so a pattern that validates produces a valid branch name. Only edge gap: overlong configured owner/id can pass UI validation yet fail at `package_branch_name` — see Minor 2.
2. **Retained literal `"vibe"` fallback (vibe_packages.py:572, 591).** **Acceptable, not blocking.** It is a generic product-name last resort reached only when no `GIT_AUTHOR_NAME`, no git `user.name`, and no `GITHUB_REPO` owner exist. The ticket explicitly describes this fallback; A6 forbids changing existing tests, and `test_github.py:3214-3219` asserts it. The real defect (non-configurable first-choice owner) is fixed, and the fallback is documented in `GH-360.md:68-69`. No concrete m0p/specific-user/specific-repo name is hardcoded in logic or UI text.
3. **`_identity_passdown` (vibe_github.py:466-488, used at :1778).** Correct try/finally restoration (pops keys that were absent, restores prior values). Independent of `_credential_passdown` (thread-local), so nesting at 1778 is safe. Not purely redundant with runner `set -a`: it is required for the standalone `ensure-mergeable` subcommand, which the merge-identity test verifies. `git()` propagates `os.environ`. One residual thread-safety caveat — see Minor 1.
4. **`read_config`/`status` reordering (vibe_github.py:894, 953).** Necessary and correct: `read_config` now issues local `git config --get` reads via `_project_git_config`, so it must be inside the credential passdown. Other `read_config` callers still work because `git()` falls back to `credential_for_git`. No observable regression; minor extra local-subprocess cost only.
5. **POST settings (vibe_web.py:4124-4205).** Atomic: all fields validated while building `values`, then exactly one `set_env_values` call; `set_env_values` itself rejects control chars and uses atomic digest write. Newline/control injection is blocked for all five keys; clearing is intentionally rejected (A4).
6. **JS (nova-project-status.js).** Visibility tied to the enabled checkbox with change listener and init sync; payload omits new keys when disabled (no stale writes); git identity sent only as a complete pair; second `VIBE_I18N.extend` block merges (verified `i18n-core.js:68-76`) with no key collisions. "Clearing identity" is not supported — acceptable under A4; see Minor 3.
7. **Doc accuracy.** `GH-360.md`, B16, current/github, current/runner match actual behavior; Limitations accurately state the missing ref-pattern warning, untracked AGENTS.md, and the unfinished full-browser-file run. `docs/import-manifest.json` adds the GH-360 entry and updates hashes for the four program files. One cosmetic note below.
8. **Test integrity.** No weakened/skipped/assertion-free tests; zero deletions; assertions exercise intended behavior (400 + unchanged bytes on invalid input, five-key write, hidden/unhidden fields, merge author/committer fields). No fabricated evidence detected.

## Findings

### Required fixes
None.

### Optional suggestions (Minor — non-blocking)

- **Minor 1 — process-global identity env mutation.** `src/vibe/vibe_github.py:466-488`, used at `:1778`. `_identity_passdown` mutates process-global `os.environ` whereas `_credential_passdown` deliberately uses thread-local state. Current invocation is a standalone CLI/subprocess, so no concurrency exists today; an in-process web caller could allow `GIT_*` to leak across concurrent requests. Suggest documenting the single-process constraint or scoping the identity via context/thread-local state.
- **Minor 2 — length edge between pattern validation and substitution.** `src/vibe/vibe_packages.py:541-556` vs `:606`. Validation uses literal placeholder words, so a pattern like `feature/{owner}/{id}` can pass POST validation but fail at branch creation if a configured owner/id exceeds the ~200-char branch limit. Suggest bounding prefill/identity length or validating with a worst-case-length representative value.
- **Minor 3 — cannot clear existing identity/pattern via UI.** `bin/web/nova-project-status.js:674-682`, `src/vibe/vibe_web.py:4180-4201`: empty values are rejected or omitted, so an existing value cannot be removed. Acceptable under A4's non-empty rule; if "overwritable" is intended to include clearing, add an explicit clear action.
- **Doc note (Minor).** `docs/features/GH-360.md:4` records the concrete branch `feature/m0p/gh-360`. A1 asks for no hardcoded owner names in documentation; this is factual work-package metadata rather than logic/help text, so it is acceptable, but it could be generalized if a strict reading is desired.

## Residual risks

- Full browser suite was not re-run at final validation (documented in `GH-360.md:105-110`); only the new field test passed in isolation. Pre-existing environment failures were shown to be baseline-identical.
- `read_config` now spawns up to two local `git config --get` processes per call when values are unconfigured; many read paths call it, so there is a small performance cost (no correctness impact).

## Verification limits

Reviewer did not run any tests or write any file; all check results are tester-supplied and attributed as such. `git rev-parse`, `git branch`, and filesystem writes were denied by the environment, so the base commit is taken from the task assignment and verified only structurally via `git diff`. The complete change set (13 paths) was nevertheless inspected in full.

Verdict: PASS
