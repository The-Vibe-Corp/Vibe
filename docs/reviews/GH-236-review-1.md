# Review Report — GH-236 (CORE-106): Remove pre-package-layout compatibility shims

**Reviewer:** independent read-only review (subagent)
**Worktree:** package worktree, branch `feature/m0p/gh-236`, HEAD = start commit `09aa8c1` (whole change set was the unstaged diff + 1 untracked file — confirmed via `git status`/`git diff`)

## Scope reviewed

Complete change set: `src/vibe/vibe_cli.py`, `src/vibe/vibe_cli_usage.py`, `src/vibe/vibe_gates.py`, `src/vibe/vibe_web.py`, `src/vibe/vibe_agent_rules.py`, `tests/unit/test_core_split.py`, `docs/import-manifest.json`, plus untracked `docs/features/GH-236.md`. Compared against start commit `09aa8c1` via `git diff`; start-commit versions of `vibe_cli_usage.py` (full) and `GATES_USAGE` inspected with `git show`. Baseline copy inspected for red-run credibility. `AGENTS.md`, `TICKET-GH-236.json`, `scripts/check-import-manifest.py`, `docs/verification-baselines.md`, `tests/unit/package_support.py`, and consumer tests read.

**Verification limits:** `python3`, `sha256sum`, and `wc` execution were denied in this review session (shell permission); the reviewer could not personally re-run unit tests, the manifest checker, or recompute SHA-256. Test/manifest results are coder-supplied and corroborated statically (see below).

## Check results personally observed

- Repo-wide grep: no `if vibe_gates is None` / `if vibe_gates:` / `if vibe_ui_config …` anywhere except prose in `docs/features/GH-236.md`; no `vibe_gates.read_env` caller in `src`/`bin`/`tests`; no `Optional[ModuleType]` left in `src` (only unrelated `types.ModuleType` at `vibe_web.py:58`); no trailing whitespace in `vibe_gates.py`.
- Line-level inspection of every remaining `except ImportError` in the repo (`vibe_runner.py:45`, `vibe_guide.py:38`, `vibe_packages.py:51/67/824`, `vibe_runs.py:57/63/69`, `vibe_cli.py:2091`, plus unrelated script/test/browser files): none guards `vibe_gates`/`vibe_ui_config`.
- Baseline verified as true start state: `vibe_cli_usage.py` byte-identical to `09aa8c1` (`git diff --no-index` reproduced the worktree diff exactly); old guards present at `vibe_cli.py:1573/1603/1760/1890`, alias at `vibe_gates.py:111`. Baseline `tests/unit/test_core_split.py` is byte-identical to the worktree version (diff empty).
- `GATES_USAGE` text compared start vs current: installed-case expression byte-identical; only the `else` fallback removed. No CHANGELOG file exists (glob), confirming the doc claim. `vibe_gates.py`/`vibe_ui_config.py` are in `scripts/setup-vibe.py:55/67` (`PACKAGE_FILES`), supporting the doc's `setup --update` claim.
- Manifest static audit: GH-236 entry is first (newest-first), dated 2026-12-06, lists exactly the 5 changed `src` files; `files` section re-hashes exactly those 5; byte deltas independently verified by arithmetic for `vibe_gates.py` (10702−10504 = 198 = exactly the 5 deleted lines incl. UTF-8 bytes) and `vibe_agent_rules.py` (28612+116 = 28728 = exactly the 2 added comment lines).
- Diff of `tests/unit/test_core_split.py` is pure addition (293 insertions, 0 deletions): no existing check weakened. New class adds **6** tests (the briefing said 5; 6 old + 6 new = the reported 12/12).

## Acceptance criteria

| # | Criterion | Status | Location / evidence |
|---|---|---|---|
| 1 | No `try/except ImportError` guarding `vibe_gates`/`vibe_ui_config` | PASS | `vibe_cli.py:21,33` and `vibe_cli_usage.py:11` normal imports; guards removed; repo-wide grep + line inspection of all remaining ImportError sites clean (`src`, `bin`, `tests`) |
| 2 | No `if vibe_gates is None` / `if vibe_gates:` (and ui_config equivalents) repo-wide | PASS | grep clean; AST-level test `test_no_compat_module_is_treated_as_optional` green (supplied 12/12); baseline contains the old guards, so the test is discriminating |
| 3 | Gates logic unchanged; `vibe gates` display unchanged | PASS | `vibe_gates.py` diff = alias deletion only (ticket Nicht-Ziel respected); `cmd_gates`/`print_gates_status` = dead-guard removal only; end-to-end CLI coverage in `tests/unit/test_gates.py:525-579` (`run_cli("gates", …)`) — green per supplied runs |
| 4 | `_ui_password`/`cmd_ui` messages/behavior preserved | PASS | Diff shows guard removal and dedent; `config_extra` call stays inside identical `try/except` with message `"Dashboard-Konfiguration: "` (`vibe_cli.py:1876-1879`); `cmd_ui`/`config_extra` covered by `test_web_api_security.py:1720-1741`, `test_lifecycle.py:495`, `test_run_control.py:1418` |
| 5 | `GATES_USAGE` matches old installed-case text | PASS | Byte-identical expression vs `09aa8c1`; fallback branch gone; new test pins composition from `vibe_gates.DEFAULTS` and absence of the fallback text |
| 6 | `read_env` removal: no production caller; helper justification true; web read equivalent | PASS | No `vibe_gates.read_env` refs in `src`/`bin`; `vibe_web.py:1064` uses `vibe_storage.read_env_file` with the identical path expression and the exact function the alias pointed to (`vibe_storage` already imported at `vibe_web.py:45`); `tests/unit/package_support.py:80` attaches `read_env` to the CLI test surface, feeding `test_project_management.py:427/715/844` — justification true |
| 7 | Tests pin the criteria; fail on start commit for the right reason | PASS (static corroboration) | 5 of 6 new tests necessarily fail on the verified baseline state (guards at the 4 cited lines, fallback text present, alias present, `vibe_gates.read_env` call present); `test_v1_permission_presets_remain_for_the_migration` passes by design (decision-pin). Tester's copied baseline file is byte-identical to the final version |
| 8 | Manifest integrity | PASS (see limit) | Static audit above; checker is strict (bytes+SHA-256 for every scoped file, unlisted/missing-file errors) and was re-run OK on the final state after the whitespace edit (coder-supplied; reviewer could not execute it) |
| 9 | Docs accuracy | PASS | `docs/features/GH-236.md` matches the code exactly (incl. the out-of-scope `vibe_sandbox` doctor fallback at `vibe_cli.py:2087-2092`); V1_PERMS decision and breaking change recorded; `V1_PERMS` genuinely consulted at `vibe_agent_rules.py:495-496`; no unrelated doc churn (only the new file) |
| 10 | Hygiene/scope | PASS | No secrets/personal paths; no config, verification, baseline, or TICKET edits (`TICKET-GH-236.json` untouched, `tests/verify-baseline.json` untouched — the 6 baseline modules match committed entries under `head_of_vibe`) |

## Findings

**Required fixes:** none.

**Suggestions (optional, non-blocking):**

1. **Minor — scanner import-form gap** (`tests/unit/test_core_split.py:174-185`): `imported_module_names` does not resolve `from vibe.vibe_gates import X` (`module="vibe.vibe_gates"` maps to `"vibe"`) or `from .vibe import X` (relative with module). A future reintroduction of a guarded import in exactly that form would slip past `test_compat_modules_are_imported_normally`. Suggestion: also add `module.split(".")[1]` when `module.startswith("vibe.")`, and the last segment for relative-with-module forms. Current repo has no such form; criteria verified independently, so informational.
2. **Minor — misleading comment** (`tests/unit/test_core_split.py:38-39`): "The alias ``read_env`` lives in this group as well." — `ALWAYS_INSTALLED` holds only module names; `read_env` is not in the tuple and is covered by separate tests. Reword to avoid confusion.
3. **Minor — evidence trail in feature doc** (`docs/features/GH-236.md:52-65`): the verification list omits that the final state (after the post-`full` whitespace-only edit in `vibe_gates.py`) was re-verified with test_core_split 12/12, check-import-manifest OK, quick exit 0, and test_gates+test_web_routes 78 OK, while the `full` run predates that edit. One sentence would make the record match the final state exactly. (Not repeating `full` is compliant: the rule requires a repeat only for broad/unclear impact or changed discovery/config/baseline — a whitespace-only edit is neither, and the delta is fully covered by the re-run checks including the byte/hash manifest check.)

**Post-edit re-verification judgment:** sufficient. The final `vibe_gates.py` differs from the start commit only by the 5-line alias deletion; the post-edit checks cover the delta (manifest re-hash of final bytes, quick syntax/manifest/secrets, `test_core_split` importing/scanning all `src`, and the gates/web consumer suites).

**Residual risks:** test-run, quick/full, and manifest-check results are coder-supplied (execution denied in this session) but are internally consistent, corroborated by baseline-state verification and byte arithmetic, and the six full-run baseline modules match the committed `tests/verify-baseline.json`. Remaining pre-package-style optional imports (`vibe_runner.py:45`, `vibe_guide.py:38`, `vibe_packages.py:51/67/824`, `vibe_runs.py:57-69`) are a different module set and explicitly out of this ticket's scope.

**Note:** the briefing said "5 new tests"; the class actually contains 6 (file total 12 = 6 pre-existing + 6 new), matching the reported 12/12.

Verdict: PASS
