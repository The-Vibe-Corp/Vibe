# Review Report — GH-183 (ARCH-002: Pfadzustand), round 1

## Change set reviewed

Full working-tree diff of `feature/korbat/gh-183` against start commit `e161221`, including the untracked new file `docs/features/GH-183.md`: 30 files, +1038/−609. Scope matches the package: 10 source files under `src/vibe/`, 18 test files + 2 test-support files under `tests/unit/` (only there), `docs/import-manifest.json`, and the new delivery doc. `tests/verify-baseline.json` and `scripts/` were not touched. No unrelated changes, no stray files.

## Evidence basis

- **Re-executed by me (read-only inspection):** the complete diffs of all 30 files; greps for legacy path state across `src/`, `bin/`, and `tests/`; reading of `vibe_paths.py`, `vibe_core.py`, `vibe_web.py` headers/module state, and `tests/verify-baseline.json`.
- **Supplied (independent tester, not re-run by me):** focused module runs (test_vibe_paths 46, test_architecture_refactor 13, plus the CLI/web/runner modules and the 14 env-restore modules), `verify.sh full` exit 0 BASELINE-OK (3067 tests, 84/87 modules; the 3 red modules match the committed baseline for this env — the baseline file is unmodified), `verify.sh quick` OK, manifest check 99 files, ruff/mypy/pylint clean. I did not re-run the full gate, per instructions.

## Satisfied criteria

- **Removal of duplicated path state (ticket core):** `_PATHS`, `_PATHS_ENVIRON`, `_PATH_GLOBALS`, `_init_path_globals`, `get_paths()`, module `__getattr__`, `reset()`, all 21 `None` placeholders in `vibe_core.py` and the 4 in `vibe_web.py` are gone — confirmed by direct grep (zero hits in `src/`) and enforced by the new AST-based contract tests (`PathStateRefactorTest` asserts no module-scope definitions/assignments for all 21 global names plus private names, and that both modules resolve via `vibe_paths.current(`). No hidden path state was reintroduced; the `vibe` proxy surface in `vibe_web` keeps only live module attributes.
- **Shared immutable object:** `Paths` is `@dataclass(frozen=True)` with 14 fields, `FIELDS` as a `ClassVar`, and 13 new read-only derived properties plus the pre-existing `opencode_url` — each property reproduces the old `_PATH_GLOBALS` derivation exactly (e.g. `conf_file` = `state/vibe.json`, `costs_file` = `install/costs.json`). Tests assert frozen behavior (`FrozenInstanceError` on `workspace`/`ui_port`) and every derived location against isolated envs.
- **Cache rule:** `current()` is environment-keyed (`functools.cache`, key = tuple of the 15 relevant env vars, lifetime = process, no invalidation — a changed env tuple yields an independent resolution). Key, lifetime, and invalidation are documented in the module comment and in `GH-183.md`'s "Decision: cache rule", satisfying the project rule for cache definitions. Import stays side-effect-free (asserted by tests); `ConfigError` propagates from `current()` and is never converted to `sys.exit` inside the library.
- **Behavior preservation:** all call sites in `vibe_cli`, `vibe_cli_sessions`, `vibe_projects`, `vibe_tmux`, `vibe_runs`, `vibe_services`, `vibe_mcp`, `vibe_core`, `vibe_web` were converted field-for-field; messages and exit codes are unchanged (new test asserts the established `Pfadkonfiguration:` CLI abort; old `main()`'s `sys.exit` path is now the `main()` wrapper around `_main()`). `prepare_runtime(RESOLVED)`, explicit port/bind/token handoff, `__main__` RESOLVED/UI_DATA restart flow, `child_env()`, dev profile/session, and profile/template overrides all preserve prior observable behavior. Two deliberate corrections are consistent with the ticket's intent: `_health` now reports the actually bound `server_address`/`server_port`, and `origin_allowed`/`restart_required`/`security_data` receive the running server's values from the handlers — with ui.json-shifted ports the old module globals (resolved without `extra_config`) could disagree with the bound server; tests are green with the corrected semantics.
- **Test integrity:** every test diff was reviewed. Assertions were ported, not weakened (`cli.LOGS` → `cli.vibe_paths.current().runtime` still asserts `_logs`; `vibe.CONF` → `paths.conf_file` still asserts the state file; new `Pfadkonfiguration` prefix test). The loader pin (`package_support.pin_current_paths`) and `dataclasses.replace(..., install=...)` fixture adjustments replicate the old import-time-resolution semantics for tests — justified isolation, not masking of a production defect, and clearly documented in the loader docstring. `runner_support` copying `vibe_paths.py` matches the new package import shape of `vibe_runs`. All test edits are confined to `tests/unit/`.
- **Docs/manifest:** `docs/import-manifest.json` has the GH-183 entry with a proper rationale and refreshed sizes/hashes for all 10 program files (validated by the supplied quick gate). `GH-183.md` is proportional, in English, accurate on field counts (14 fields, 13 derived properties), documents the cache decision and the test-isolation limitation.

## Blockers

None.

## Optional suggestions (non-blocking)

1. `package_support.pin_current_paths(None, module)` leaves a process-wide binding active after `load_cli_surface`; any future test that relies on live `current()` in the same module would be shadowed. Consider recording this in `docs/known-issues.md` alongside the already-documented `test_vibe_paths`/`test_architecture_refactor` single-process limitation (currently only in `GH-183.md`), so the constraint survives after the delivery record ages out.
2. The living path-model doc `docs/features/V-006.md` still references `bin/vibe_paths.py` (stale since the GH-182 module move) and does not yet mention `vibe_paths.current()` as the access path. A short maintainer-facing note there would keep the living doc aligned with the architecture this package introduces.
3. `_resolve_current`'s cache grows unboundedly with distinct env tuples for the process lifetime. Practically bounded (stable env; restarts use `execv`), and consistent with the documented lifetime — noting only for completeness; no change required.

Verdict: PASS
