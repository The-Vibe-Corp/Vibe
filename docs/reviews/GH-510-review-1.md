## Review — GH-510 (round 1)

**Change set reviewed:** working-tree diff against `bca19c0` — `tests/unit/test_setup_systemcheck.py`, `docs/features/README.md`, `docs/import-manifest.json`, `docs/known-issues.md`, and new untracked `docs/features/GH-510.md`. `TICKET-GH-510.json` excluded as runtime state. No imported program file under the manifest scopes changed (`src/vibe/vibe_cli.py:3032,3061` was read only to confirm how `doctor_entries()` consumes `shutil.disk_usage`).

### Satisfied criteria (shared evidence)

- **Module stable green under parallel full load / no weakened language check / no baseline extension:** `DoctorFixture.setUp` (`tests/unit/test_setup_systemcheck.py:171-180`) adds one patcher for `vibe_cli.shutil.disk_usage` returning `SimpleNamespace(free=100 * 2**30)`, matching the precedent at `tests/unit/test_ui_language_consistency.py:2867-2869`. The production code reads only `.free` (`src/vibe/vibe_cli.py:3033,3042,3062-3063`), so the lambda satisfies both `disk_workspace` (`> 10 GiB`) and `disk_home` (`> 5 GiB`) with passing `ok` values, while fixing `params["bytes"]`, the GB labels, and `ok` flags across the `en`, `de`, and default calls. The patcher is started in the existing `patchers` loop and registered with `self.addCleanup(patcher.stop)` (`:182-184`), so teardown is clean. The diff adds no other changes to the test file: all assertions in `test_doctor_entries_are_english_by_default_and_german_on_request` (`:299-358`), including full-dict `self.assertEqual(en, default, ...)`, remain intact. `tests/verify-baseline.json` is untouched.
- **No other test in the module depends on real disk values:** grep of `disk_|bytes|GB|disk_usage` in `tests/unit/test_setup_systemcheck.py` shows only key-set/group checks (`:56-57,326`) and synthetic `_doctor_entry("disk_home", False, ...)` fixtures (`:1568,1762`); CLI/subprocess tests assert keys, labels, and hints, not disk bytes. `test_every_failing_entry_has_a_copyable_remediation` still has the failing `workspace_writable` row by construction.
- **Evidence:** supplied results cover the focused module (`55 tests OK`), red simulation on the unchanged baseline with alternating `disk_usage` (fails at baseline line 305, the `en == default` assertion), green result of the same wrapper on the fixed worktree, `quick` (exit 0, 142 manifest files), `package` (exit 0), and `full` (`tests=4763 failed_modules=9`, with `tests.unit.test_setup_systemcheck` passing in 7.748 s and not in the failed set). These are supplied observations, not re-run by this reviewer. `docs/features/GH-510.md` records them accurately; `docs/import-manifest.json` adds a GH-510 `aenderungen` entry in the established format, and the `files`/`scopes` hashes stay valid because only tests/docs changed.

**Material evidence gap / limitation (non-blocking for GH-510):** the supplied `full` run exited 7 due to `tests.unit.test_setup` (`SetupApiTest.test_get_setup_returns_no_project_guide_by_default`, `TimeoutError`), not baseline-`BASELINE-OK`. The supplied isolation evidence (passes on worktree and unchanged baseline copy) supports a load-dependent flake unrelated to this change, and `docs/known-issues.md:75-90` records it without extending the baseline, as the ticket requires. That flake still needs its own fix before the release gate can be clean.

### Optional suggestions (Minor)

1. `docs/known-issues.md:88` states the `test_setup` timeout is "pre-existing" based on isolated passes on the baseline copy; no baseline *full* run reproduced the signature. Consider qualifying this as inferred from isolation plus the absence of changes to that module (e.g. "consistent with a pre-existing load-dependent flake").
2. `docs/features/GH-510.md:38` cites `test_setup_systemcheck.py:305`, which is the baseline line number from the red simulation; in the fixed file the assertion is at `:315`. Adding "baseline" before the path would avoid confusion.

No Critical, High, or Medium findings.

Verdict: PASS
