# GH-153 (AP-REFACTOR-02) — Independent Review, Round 1

## Change set and evidence boundaries

Reviewed the complete uncommitted working-tree change against `a2fc2a8`:

- Modified: `bin/vibe`, `bin/vibe-web.py`, `docs/import-manifest.json`
- New: `docs/features/GH-153.md`
- No test, fixture, `bin/vibe_paths.py`, or other module changes were present.
- `git diff --check a2fc2a8` completed without findings.

I did not run tests, modify files, or commit anything. Test and probe results below are **supplied evidence**, not independently reproduced.

## Acceptance criteria

### Import creates no files or directories — supported

The import-time `vibe_paths.resolve()` calls and all dependent global derivations were removed from both module heads. The remaining `_PATH_GLOBALS` lambdas are not evaluated during import. PEP-562 `__getattr__` resolves only when a preserved public attribute is accessed, not while defining the module.

The supplied import probe observed zero resolve calls for each import and no created HOME, workspace, `_logs`, or `_toolchain` directories. Existing assertions in `tests/unit/test_vibe_paths.py:519-552` also remain intact and check the public attributes, absence of runtime files, and absence of process/server starts. No test assertions were weakened.

`_PATHS_ENVIRON = dict(os.environ)` is acceptable here: it reads process state only and performs neither path resolution nor file access. It preserves the former import-time environment semantics when tests restore `HOME`/`VIBE` before accessing `PATHS`.

### `vibe_paths.resolve()` first runs on `get_paths()` and is cached — supported

Both implementations use `_PATHS is None`, resolve inside that branch, and return the cached object thereafter. The supplied probe observed exactly one resolve call across two `get_paths()` calls for each module.

The import-time default argument `runtime=LOGS` was removed from `_ask_autonomous`; no remaining eager path-derived default argument was found. The additional runtime resolutions in `cmd_ui`, `cmd_paths`, and `_startup_config` are explicit pre-existing operations, not import side effects or failures of the `get_paths()` cache.

### Existing functions and observable surface remain unchanged — supported

Static inspection found the derived values equivalent to their former definitions. In particular:

- `vibe.PATHS`, `vibe.TPL`, `vibe_web.PATHS`, and `vibe_web.PORT` remain readable through lazy initialization.
- `_init_path_globals()` uses `setdefault`, preserving overrides such as `cli.TPL`.
- `TOKEN`, `INSTANCE`, `UI_DATA`, and `SESSIONS` remain unchanged.
- `bin/vibe-web.py::__main__` still applies `_startup_config()` results to `PORT`, `BIND`, `TOKFILE`, and `INSTFILE` before `prepare_runtime()`.
- `_startup_config()` retains its deliberate second resolution for `ui.json` and start overrides.
- Direct runtime `PATHS` consumers were converted to `get_paths()`; derived-global consumers have direct or call-chain initialization.

Supplied verification supports this inspection:

- `bash scripts/verify.sh full`: exit 0, 2905 tests, 80/83 modules, `BASELINE-OK`.
- `tests.unit.test_vibe_paths`: 39 tests OK.
- Four focused runtime modules: 185 tests OK.
- Existing assertions covering profiles, ports, sessions, `PATHS`, `TPL`, and runtime behavior were not changed.

The supplied full run reported `test_private_server`, `test_project_guide`, and `test_sandbox` missing under the accepted baseline. Pylint was unavailable, so `test_code_quality` skipped. These are residual evidence limitations, but the configured acceptance run was `BASELINE-OK` and the central refactor is additionally covered by the direct import/cache probe.

### File scope, manifest, and feature documentation — supported with the explicit package exception

The literal ticket scope is superseded only by the explicitly required project-gate documentation and manifest maintenance. No unrelated scope expansion was found.

The manifest diff contains only:

- Updated byte counts and SHA-256 values for `bin/vibe` and `bin/vibe-web.py`.
- One GH-153 `aenderungen` entry.

The supplied manifest check reports OK for 72 files. The feature document is proportional and accurately records the lazy `__getattr__`, override-preserving initialization, environment snapshot, manifest exception, verification, and the deliberate `_startup_config()` resolution.

## Findings

**Critical / High / Medium:** None. No blockers.

**Low — suggestion:** `docs/features/GH-153.md:1` has a German title although the project requires feature documentation in English. Consider changing it to “Import without path or filesystem work.” The remainder of the document is English; this is non-blocking.

Verdict: PASS
