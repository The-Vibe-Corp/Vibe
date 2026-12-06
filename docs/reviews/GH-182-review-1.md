# Review Report — GH-182 (ARCH-001: Paketstruktur), Round 1

**Change set reviewed:** working tree of `/var/log/custom/vibe-dev/worktrees/vibe-GH-182-mnkkbbg3` (branch `feature/korbat/gh-182`) against start commit `e26458b`, per `git status --short` and per-path diffs with rename detection. Scope as announced: 34 modules `bin/vibe_*.py` → `src/vibe/` (incl. `vibe-web.py` → `vibe_web.py`), thin launchers `bin/vibe` / `bin/vibe-web.py` / `bin/vibe-run.sh`, `pyproject.toml`, `scripts/setup-vibe.py` split, small script adaptations, `docs/import-manifest.json`, 60+ adapted test files, new `tests/unit/test_package_structure.py` + `tests/unit/package_support.py`, `docs/features/GH-182.md`. Baseline file `tests/verify-baseline.json` unchanged (not in `git status`), as claimed.

**Evidence basis:** I am read-only; all test/pylint/ruff/mypy/`verify.sh` results cited below are **supplied**, not re-executed by me. Code-level claims are my own inspection of diffs and current sources.

## Satisfied criteria (grouped by shared evidence)

**C1 — Package + SPEC alignment, basenames preserved** (`bin/vibe*` renames, `pyproject.toml`, contract tests)
- SPEC.md:213–225 and docs/DEVELOPMENT.md:12–28 name `src/vibe/` as the target layout; the doc's "src/vibe instead of root vibe/" decision is correctly grounded there. Ticket's acceptance ("Umsetzung, Tests und Linter grün") matches.
- `src/vibe/` holds exactly the 34 modules with preserved basenames (rename map in `git status`; `PACKAGE_MODULES` in tests/unit/test_package_structure.py:39–74 matches `setup-vibe.py:PACKAGE_FILES` 1:1, cross-checked).
- `pyproject.toml`: PEP 621 `[project]`, dynamic version from `VERSION`, `package-dir {"" = "src"}`, `packages=["vibe"]`, console script `vibe = vibe.vibe_cli:main` (matches `main()` + added `if __name__ == "__main__"` in `vibe_cli.py:2638–2641`), Ruff `src` root, mypy path; obsolete E402 ignores gone.

**C2 — Import hygiene, acyclic graph, no side effects**
- Grep over `src/`: no `sys.path` mutation, no `SourceFileLoader`/`spec_from_file_location`, no `wrong-import-position`/E402 suppressions remain. Fallback loader blocks removed in `vibe_settings.py` and `vibe_ui_config.py` (diff-verified).
- Structural enforcement: `test_no_sys_path_manipulation`, `test_no_bare_sibling_module_imports`, `test_no_wrong_import_position_suppression` (AST, test_package_structure.py:151–171); `ImportGraphTest` acyclicity incl. bare-sibling imports (test_architecture_refactor.py:194–221); `CoreImportSideEffectTest` patches Popen/run/execvp and asserts no workspace/home writes (254–281). All supplied green; my static read of all 34 module import headers found no cycle.
- `test_code_quality` was **strengthened**, not weakened: missing modules now raise `AssertionError` instead of skip, new `fatal`/`import-error` guards prevent linting past unresolvable imports, new dedicated wrong-import-position check on `vibe_core.py`/`vibe_web.py`; only the obsolete `vibe-web.py` invalid-name special case was removed (name is now a valid module). Supplied: 3 tests OK, 0 findings outside the documented exception list.

**C3 — Launchers, paths, runner, web, installer**
- `bin/vibe` / `bin/vibe-web.py`: PYTHONPATH prepend + `execvpe … -m vibe.vibe_cli|vibe_web`, no `sys.path`; `bin/vibe` 100755 + shebang pinned by `EntrypointLaunchContractTest` (incl. real `paths --json` launch). `bin/vibe-run.sh` exports `$SCRIPT_DIR/../src` and execs `-m vibe.vibe_runner`.
- `vibe_paths.source_root()` (vibe_paths.py:152–160): three dirnames — correct for repo (`<repo>/src/vibe/…`) and install (`<install>/src/vibe/…`); only this function changed vs. old file. `code_bin` stays `<source>/bin`; `vibe_web.HERE` = root + `/bin`, all `STATIC_FILES` entries are `web/…` → static root unchanged.
- Runner: `_python` (vibe_runner.py:338–353) maps scripts under `BIN=<install>/src/vibe` to `-m vibe.<stem>`; `BIN` is a module global set by `_setup_paths` (`global` declaration at :2184, assignment :2210). `VIBE_CLEAN_ENV` (vibe_runner.py:48–57) does not strip `PYTHONPATH`, so children inherit it (set by `vibe-run.sh`/launcher; tests invoke via `vibe-run.sh`, e.g. runner_support.py:74). Distrobox re-exec in `vibe_cli.main()` (:2556–2567) now uses `os.path.join(vibe_core.BIN, "vibe")` after `get_paths()` — path valid in both layouts.
- Web restart (`vibe_web.py:3349`) re-execs `-m vibe.vibe_web`; works because the launcher's `PYTHONPATH` is inherited (same dependency class as the new import requirement of the module itself — see residual risks).
- `setup-vibe.py`: `LAUNCHER_FILES` (3) + `PACKAGE_FILES` (35 = `__init__.py` + all 34 modules, :42–84); plan/`_install_sources`/`detect_existing`/`verify_installation`/`uninstall` (incl. `src/vibe` and `src` rmdir)/`--uninstall` dry-run/existing-summary all split consistently; `test_install_lifecycle` asserts test mirror == setup lists. Starter/desktop/check-syntax/release/verify_engine diffs are 1–4 lines each (path updates); covered by supplied green `test_release`/`test_bazzite_starter`/manifest+syntax gates, not individually re-read.

**C4 — Lint fixes semantics-preserving**
- `vibe_storage.valid_branch_name` (:57–66): regex and conditions byte-identical to the two old inline checks; `vibe_github.branch_name` (:137) raises the same `ValueError`, `vibe_runs._clean_registry_branch` (:1569) returns `""` — behavior unchanged.
- `WorktreeRegistry.get/unregister`: `id`→`entry_id` is positional-safe; both call sites use positional args (`vibe_cli.py:728`, `vibe_tmux.py:77,126`); `register` keeps `id` with a documented compat disable.
- `_find_open_pull_request`: unused `project` dropped; sole call site updated (`vibe_github.py:1383`).
- Web path globals: `_PATHS_CACHE` dict replaces the `global` statement; `PORT/BIND/TOKFILE/INSTFILE` initialized `None`; `_init_path_globals(paths)` differs from old `setdefault` only for a pre-set `None` value, which nothing sets before `get_paths()`; `__main__` still overrides PORT/BIND from RESOLVED after `get_paths()` (same order). No leftover `_PATHS` references, no `global` statements.
- Implicit-concat merges are byte-identical strings; `vibe_services` adds only annotations. No assertion weakening found in the inspected test diffs; baseline untouched; `test_activity_ui`/`test_settings_ui` reproduce the same pre-migration baseline failures (consistent with "no baseline entry added").

**C5 — Documentation**
- docs/features/GH-182.md is accurate on layout, `source_root`, launcher/runner/web/installer behavior, lint cleanup, and decisions; verification records state command, result, and limits. Proportional.

## Blockers

None.

## Suggestions (optional, non-blocking)

1. **`src/vibe/vibe_github.py:1510`** — `# pylint: disable=unused-argument` on `merge_pull_request` covers the whole signature while only `package_id` is unused (`project_path` is used at :1519). Narrowing or dropping it keeps the guard active for future edits.
2. **Update does not prune stale flat modules** — `install_program_files` (scripts/setup-vibe.py:991–1065) writes the new layout but leaves old `bin/vibe_*.py` files of a pre-ARCH-001 installation in place, and `uninstall` no longer knows them. Functionally inert (launchers ignore `bin/`), but docs/features/GH-182.md:77–78 ("an update moves existing flat modules into `<install>/src/vibe`") overstates this. Either prune obsolete flat files on update or reword to "installs the package modules alongside".
3. **`src/vibe/vibe_packages.py:812` / `vibe_cli.py:2062`** — `# noqa: PLC0415` references a rule outside the enabled Ruff select list; inert, cosmetic.
4. **`tests/unit/test_work_packages.py:2946`** — docstring still says "Quelltext `bin/vibe_runner.py`" while the constant (:2506) points to `src/vibe/vibe_runner.py`.

## Evidence limitations / residual risks

- I could not execute any checks; RED run, 22-test contract result, pylint/ruff/mypy/quick/full/browser results are supplied. The supplied "22 tests OK" matches the current two contract files (11 + 11 tests, counted from source); the RED run's internal count could not be independently reproduced.
- Package modules are no longer self-sufficient when executed as plain files (e.g. `python3 src/vibe/vibe_web.py`) without `src` on `PYTHONPATH`; supported entry points remain the launchers, and the restart path inherits the launcher environment. Any undocumented direct-file invocation pattern would break — none found in tests or scripts.
- Not individually read: the 1–4-line diffs of `vibe_starter.py`, `vibe-desktop.py`, `check-syntax.py`, `build-release.py`, `verify_engine.py`, and the full `docs/import-manifest.json`; they are covered by the supplied green manifest/syntax/release/starter gates.

All required criteria are supported by implementation and verification evidence; only optional suggestions remain.

Verdict: PASS
