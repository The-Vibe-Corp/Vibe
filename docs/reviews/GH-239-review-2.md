# Review Report — GH-239 (RUN-105), Round 2: Post-PASS janitor delta

**Worktree:** the GH-239 package worktree, branch `feature/m0p/gh-239`, review-1 baseline state on top of start commit `982bf64`
**Scope of this round:** the janitor delta after `docs/reviews/GH-239-review-1.md` — only `src/vibe/vibe_runner.py` and `docs/import-manifest.json`. Reviewer: independent, read-only. Language: English (project rule).

## Summary

The janitor split `validate_config` and `prepare_platform_config` further into named helpers. I compared every new helper line by line against the review-1 code (which I had verified against the baseline snapshot in round 1) and found strictly behavior-preserving extraction: identical logic, identical `ValueError`/`tee` texts, identical order of validation, side effects, and result construction. The four target functions are unchanged and still ≤60 lines (35/60/57/30). The manifest and `docs/features/GH-239.md` match the actual state, both review-1 suggestions were incorporated into the doc, and no test file or unrelated file changed.

**Findings:** 0 critical, 0 high, 0 medium, 0 minor. No blockers.

## Change set — how it was verified

No shell/git access in this review session (as in round 1); verification via the baseline snapshot, the review-1 readings I hold in full, the manifest integrity logic, and line-anchored comparisons:

- `scripts/check-import-manifest.py` (coordinator-supplied, OK, 107 files) proves every in-scope file matches its manifest entry and every in-scope file is listed. I confirmed the manifest's `files` list differs from the review-1 state in exactly one entry: `src/vibe/vibe_runner.py` → 159640 bytes, SHA-256 `0d1b5adae07612c8e415eb05fe83d2a5906dd009fa956deef58b59059aa46feb` (manifest lines 2824–2826), replacing review-1's 158593/`e2268cff…`. Neighbor entries (`vibe_runner_git.py` 5287/`f2992ebe…`, `vibe_runs.py` 83471/`6e7de23e…`, `vibe_sandbox.py` 55660/`2401eaa4…`, `vibe_services.py` 27743/`af8b9453…`, `bin/vibe`, `bin/vibe-run.sh`, `scripts/setup-vibe.py`, `VERSION`, `pyproject.toml`) are identical to the baseline/review-1 entries at unchanged line positions. The GH-239 `aenderungen` entry now carries an additional sentence documenting the structural split — consistent with the established "necessary package exception" manifest pattern.
- The contract test file is unchanged: line-anchored spot checks against my full round-1 read (`_BlockedEnviron` at line 70, purity test at 391–401, `TARGETS` at 647, `test_reduced_functions_stay_at_most_60_lines` at 681) match exactly.
- No other docs/features file changed in this round beyond the GH-239.md post-review section.

## Findings by focus area

### 1. `validate_config` split (92 → 17 lines)

Locations: `validate_config` 2433–2449 (17 lines), `_validate_team_config` 2343–2365 (23), `_validate_legacy_models` 2368–2387 (20), `_validate_legacy_opencode` 2390–2430 (41) — all figures match the coordinator's claim; pre-states match review-1 (92 lines, measured 2343–2434).

- `_validate_team_config`: identical `_resolve_team_for_project(..., "opencode")` call, identical model/opencode extraction, identical GH-226 comment and `team_disabled = sorted(set(vibe_agents._global_agent_map()) - members - set(vibe_teams.OPENCODE_AGENTS))` computation. Returns the four-tuple; `validate_config` still applies `tuple(...)` to the disabled lists when constructing `ProjectConfigLayer` — same as review-1.
- `_validate_legacy_models` / `_validate_legacy_opencode`: checks, order, and every error text byte-identical to review-1/baseline ("'modelle' in der Agentenauswahl muss ein Objekt…", "Ungültiger Agentenname…", "Das Modell…Zeichenkette…", "…keine Leerzeichen…", "'opencode' … muss ein Objekt mit general/explore sein.", "Der opencode-Eintrag…", "'aktiv'…JSON-Bool…", "Das Modell des opencode-Agenten…").
- Dispatch order preserved: in the legacy branch `models` is computed before `opencode` (same sequential error precedence as before); `team_mode` computation unchanged (`bool(teams_dir) and vibe_teams is not None and vibe_teams.configured(teams_dir)`); public signature `(project, teams_dir=None, ticket_team="")` unchanged.
- Empty/`None` `opencode` handling unchanged (`{"opencode": None}` → `{}`).
- Evidence: contract suite's `ValidateConfigLegacyTest` (13 tests) exercises all these texts against the split code — 53/53 OK post-janitor (coordinator-supplied).

### 2. `prepare_platform_config` split (74 → 30 lines)

Locations: `prepare_platform_config` 3394–3423 (30), `_apply_platform_instructions` 3328–3349 (22), `_merge_project_into_environment` 3352–3391 (40) — match the claims; pre-state matches review-1 (74 lines).

- `_apply_platform_instructions`: identical `_capture_stdout(_python(..., "platform-instructions", "--directory", config.state_dir))` invocation, identical `lines[-1]` extraction, identical empty/nonexistent-file abort ("ABBRUCH: Die Plattform-Anweisungen konnten nicht geschrieben werden…"), returns path or `None`. The subprocess return code remains deliberately ignored, as before.
- `_merge_project_into_environment`: identical `merge_project_config(os.path.join(config.project, ".vibe", "agents.json"), path, flag, teams_dir=config.state_dir)` call; error → `_append_text(config.log, …)` first; `merged is None` → abort text 1; falsy `merged` → abort text 2 (both texts byte-identical); then `getsize > 0` → `has_project_models` (OSError → 0), flag unlink (OSError swallowed), `os.environ["OPENCODE_CONFIG_CONTENT"] = merge_result.merged`; returns `(has_mcp_overrides, has_project_models)`.
- Orchestration in `prepare_platform_config`: host baseline captured before the branch; defaults from `config.platform_instructions_path`/`config.project_models_flag` preserved; the pre-merge flag unlink (`config.log + ".projektmodelle"`) still happens after the platform-instructions step and before the merge, exactly as in review-1; `PlatformConfigResult` fields identical, with `base_opencode_config_content` still read from the environment after the merge. Both abort paths return `None` before any env write, as before.
- No state/order/side-effect deviation found.

### 3. Target functions and public API

- `merge_project_config` 2528–2562 (35), `_load_settings` 3234–3293 (60), `_setup_paths` 2991–3047 (57), `_setup_environment` 3487–3516 (30) — all bodies byte-identical to the review-1 state (only line-shifted by +15 from the new validate helpers); all ≤60.
- `merge_layers` (2474–2525) unchanged, still pure. `read_project_env` (2282), `read_global_settings` (2326), `prepare_sandbox` (3426), `prepare_server` (3467), `prepare_*` signatures unchanged. No public API change.

### 4. Documentation and manifest consistency

- `docs/import-manifest.json`: bytes/SHA for `vibe_runner.py` match the coordinator's claim (159640 / `0d1b5ada…`); the disk file matches per the supplied manifest check; the `aenderungen` entry honestly documents the post-review split.
- `docs/features/GH-239.md` "Post-review edits" section (lines 187–218) is accurate against the code I read: line counts (92→17, 74→30, plus the four target lengths), helper names, unchanged-contract claims, refreshed manifest figures, and the explicit note that review-1's 158593/`e2268cff…` describe the pre-janitor state. Both review-1 suggestions are now recorded in "Behaviour preserved" (lines 158–171): the profile-dependent port default, the `VIBE_INSTALL`/`VIBE_RUNTIME` fallback change, the new exit-2 `ConfigError` aborts, and the widened port acceptance with the changed message — matching my round-1 findings.

## Check results

Coordinator-supplied (not reproduced by me): `tests.unit.test_runner_config_layers` 53 OK; `test_teams`+`test_runner_package_phases`+`test_mcp_disable` 162 OK; `test_sandbox`+`test_private_server` exit 0 (15 pre-existing skips); `check-import-manifest.py` OK 107 files; `ruff check`/`ruff format --check` clean; `verify.sh quick` and `package` exit 0; AST lengths 35/60/57/30 plus `validate_config` 17, `prepare_platform_config` 30 — the last two independently confirmed by my line reads. The earlier `verify.sh full` (BASELINE-OK, 3363 tests) ran pre-janitor; per AGENTS.md a full repeat is required only when impact is broad or unclear — this delta is narrow and structural, and it is covered by the contract suite (architecture guard + behavior) and the focused behavior suites. Proportionate.

## Verification limits

- No git access; per-file assurance rests on the manifest↔disk enforcement (in scope), the baseline snapshot, line-anchored comparison with my complete round-1 reads, and the unchanged-line-position spot checks. Out-of-scope docs/tests files other than the ones read were not individually diffed.
- All check runs cited above are coordinator observations; the code-level equivalences are my own verification from reading.

**Suggestion for the record (non-blocking, no action needed):** none — both round-1 suggestions are already incorporated.

Verdict: PASS
