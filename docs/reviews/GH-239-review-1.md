# Review Report — GH-239 (RUN-105): Configuration loading, merging and validation split into separate testable functions

**Worktree:** the GH-239 package worktree, branch `feature/m0p/gh-239`, start commit `982bf64`
**Reviewer:** independent, read-only. **Language:** English (project rule).

## Summary

The package splits the four largest non-phase functions of `vibe_runner.py` into small, individually testable parts while preserving behavior. I compared all four refactored regions and the new helpers line by line against the baseline snapshot and found equivalent semantics (merge rules, error texts, check/export order, exit codes, result fields). The new contract suite (53 tests) proves the overlay order with conflicting values, the purity of `merge_layers` (filesystem and environment blocked), non-mutation of inputs, and the ≤60-line cap via AST. The documentation maps the ticket's stale names onto the real semantics explicitly and defensibly. No blockers; two non-blocking documentation/behavior hints.

**Findings:** 0 critical, 0 high, 0 medium, 2 minor (suggestions) + 1 process note.

## Change set — how it was verified

Shell/Git was denied in this review session. The scope was established instead as follows:

- Full read/line comparison of the four reported modified files against the baseline snapshot (`vibe-GH-239-08rnxtyd-baseline`, start state without `.git`).
- Manifest as an integrity proxy: `scripts/check-import-manifest.py` enforces size+SHA256 for every file under its scopes (`install-vibe.sh`, `bin`, `src/vibe`, `data/models.json`, `templates`, `scripts/setup-vibe.py`, `setup-vibe.cmd`, `VERSION`, `pyproject.toml`) and requires every in-scope file to be listed. I compared the `files` lists baseline↔worktree entry by entry: the path list is identical, only `src/vibe/vibe_runner.py` changed (bytes 153150→158593, SHA `b422f096…`→`e2268cff…`); one new `aenderungen` entry for GH-239 at the top. `tests/verify-baseline.json` is byte-identical. Therefore no program file other than `vibe_runner.py` was changed.
- Full reads of the two new files (`tests/unit/test_runner_config_layers.py`, `docs/features/GH-239.md`); the README/runner.md changes are each exactly one line.
- **Limit:** files outside the manifest scopes (docs/tests beyond the four reported ones plus the two new files) were not individually diffed against the baseline; this is indirectly supported by the green full run including the documentation/hygiene checks. The two new files were confirmed as genuinely new (absent from the baseline).

## Acceptance criteria

| Criterion | Status | Location / evidence |
|---|---|---|
| None of the four functions over 60 lines | PASS | `vibe_runner.py`: `merge_project_config` 2513–2547 (35), `_load_settings` 3219–3278 (60), `_setup_paths` 2976–3032 (57), `_setup_environment` 3450–3479 (30) — verified by reading; backed by `RunnerFunctionSizeTest.test_reduced_functions_stay_at_most_60_lines` (AST `end_lineno-lineno+1 ≤ 60`). The supplied AST figures match my reads. |
| `merge_layers` testable without a filesystem | PASS | Pure implementation (only `copy.deepcopy` + dict operations); `MergeLayersPurityTest.test_merge_runs_with_blocked_open_environment_and_paths` blocks `builtins.open`, `os.environ`, `os.stat`, `os.getenv`, `os.path.*`. Non-mutation is proven separately (`test_inputs_are_not_mutated`, including result→input isolation). |
| Step 1: split into `read_project_env` / `read_global_settings` / `merge_layers` / `validate_config` | PASS | Lines 2282, 2326, 2459, 2343; facade 2513. Error texts byte-identical to the baseline (e.g. "…keine mergefähige Inline-Konfiguration.", "OPENCODE_CONFIG_CONTENT: 'instructions' muss eine Liste sein."). The former `_read_project_agents_config` became `read_project_env`; the second baseline call site (team application, baseline 1615 → new 1655) uses the new name. |
| Step 2: `_load_settings` returns a `RunConfig`; file reading separated from validation | PASS | Helpers `_read_harness_selection`, `_read_gate_values` (reading) vs. `_validate_agent_and_model`, `_sanitize_resume_values`, `_validate_limits` (validating); identical check/side-effect order, identical `tee` messages, identical 22 exports in identical order (`_export_settings` ↔ baseline 3084–3108), same `replace(config, **fields)`. |
| Step 3: `_setup_paths` relies on `vibe_paths.current()` | PASS | Line 2989; a `ConfigError` goes to stderr + `SystemExit(2)` (exit code 2 as before); all remaining derivations (`bin_dir`, `runs_py`, `packages_py`, run name, log/server files, password file, tmux session, RUN_ID/RUN_SESSION exports) unchanged. `opencode_port=str(paths.opencode_port)` preserves the historical string type. |
| Step 4: `_setup_environment` split into prepare steps | PASS | `prepare_platform_config` (3313), `prepare_sandbox` (3389), `prepare_server` (3430); delegation order + result propagation backed by `SetupEnvironmentDelegationTest`. Semantics equal: sandbox verdict before server args; `server_is_up` remains short-circuited after the mcp/models/password checks; `private_server` rule identical. The naming deviation (`prepare_runtime_dirs` → `prepare_platform_config`) is documented in GH-239.md. |
| Step 5: overlay order fixed by tests, parameterized, conflicting values | PASS | `MergeLayersOverlayTest.test_overlay_conflicts_resolve_to_the_project_layer` — 13 subTest cases with conflicting defaults/global/project values across the `agent`/`agents` maps, opencode models, `team_disabled`, instruction append without duplicates, MCP stubs; plus top-level-replacement and replace-not-merge cases. |
| No new configuration keys | PASS | No new keys in the merge/config layer; validation regexes and accepted fields unchanged. |

## Behavior preservation (from reads, not executed)

- **Merge semantics:** the flag file is written exactly when `models or opencode_models or opencode_disabled`, before parsing `OPENCODE_CONFIG_CONTENT` (identical order to the baseline, hence identical flag-on-error behavior); `_merge_ensure_map`/`_merge_set_entry` are lifted copies with identical messages; instructions appended with dedupe; stubs applied after instructions into `mcp.servers` with `has_mcp_overrides=1` exactly when stubs exist; `json.dumps(..., ensure_ascii=False)` retained. Stubs are computed before the merge instead of after — no observable difference, since the environment variable remains untouched until `prepare_platform_config`.
- **`_load_settings`:** side-effect order (packages check → agent/model → resume sanitizing → harness → gates → pi check → limits → hint → log rotation → action file → exports) identical to the baseline; `repair/assist` rounds `int(x or default)` identical (including the identical crash behavior for non-numeric gate values).
- **`_setup_paths`:** missing-VIBE abort, makedirs + resolve, `server_failed_file` unlink, password pop/set all present; port validation now lives in `vibe_paths.validate_port` (same 1–65535 range, same exit 2).
- **`_setup_environment`:** host/base inline config, platform-instructions path, project-models flag (size>0 check + unlink), sandbox verdict and abort messages, stream filter and summary fields all equal.

## Test quality

- Tests assert domain behavior (overlay outcomes, error classes, purity, abort contracts), not implementation details; the AST size guard is the one deliberately architecture-flavored test, demanded by the ticket criterion.
- The team branch of `validate_config` is deliberately not duplicated and covered by the existing `test_teams.RunnerTeamsTest`/`PackageTeamIsolationTest` (which call `merge_project_config` end to end with `teams_dir`); MCP stubs by `test_mcp_disable`; `_setup_environment` E2E by `test_sandbox`/`test_private_server` through the real `vibe-run.sh`; resume/export-side behavior by `test_session_continue` etc. Sufficient.
- `runner_support.runner_config` is reused rather than inventing a new fixture. No secrets or private paths in tests or docs.

## Supplied check results (not reproduced by the reviewer)

Red run on the start state (53 tests: 8 failures + 52 errors — subTest counting explains more than 53 result lines); final focused runs (53 OK; 162 OK teams/phases/MCP; 126 OK sandbox/private-server; 100 OK local-git/setup), manifest check OK 107 files, ruff clean, `verify.sh quick`/`package` exit 0, `full` **BASELINE-OK exit 0** (3363 tests, 91/97 modules; the six known-red modules ⊆ unchanged baseline — I confirmed `tests/verify-baseline.json` is unchanged). These are accepted as the coordinator's observed results.

## Findings

**Required fixes:** none.

**Suggestions (non-blocking):**

1. **Minor — document the remaining `_setup_paths` deviations completely.** `docs/features/GH-239.md` ("Behaviour preserved", lines 156–159) names the port/profile default deviation but not: (a) when `VIBE_INSTALL`/`VIBE_RUNTIME` are unset, defaults now come from `vibe_paths` (workspace-based, profile-dependent, personal config file) instead of `$VIBE/_toolchain`/`$VIBE/_logs`; (b) any `vibe_paths.ConfigError` (e.g. control characters in path environment values, dev-profile path conflict) now aborts with exit 2, where the baseline only validated the port. The practical impact is low — managed runs inherit the fully resolved path environment from the dashboard/CLI process (B17) — but one sentence in GH-239.md would make the behavior record complete.
2. **Minor — port acceptance slightly widened.** `vibe_paths.validate_port` accepts surrounding whitespace and a leading `+` (`" 4096 "`, `"+4096"`), which the baseline regexp `^[0-9]+$` rejected, and the abort message is now the generic vibe_paths text instead of "VIBE_OPENCODE_PORT muss eine Zahl zwischen 1 und 65535 sein." No existing test pinned the old message; the doc says it "names the cause". Worth an optional mention; no correction required.

**Process note (handoff, not a code finding):** AGENTS.md requires a Trillium page (in German) describing the realized scope as an additional documentation target. Its status was not reported to me; the coordinator should confirm/complete it before commit.

## Verification limits

- No shell/git access in this review session; the scope was established via the baseline-snapshot comparison plus the manifest integrity logic described above. Out-of-scope files (docs/tests beyond the four reported ones plus the two new files) were not individually diffed.
- Check results (unit runs, ruff, verify.sh quick/package/full, AST lengths) are supplied coordinator observations; only the parts verifiable by reading (line counts, doc figures 189/186/96/139 before and 35/60/57/30 after, manifest bytes/SHA changes) were independently confirmed.

Verdict: PASS
