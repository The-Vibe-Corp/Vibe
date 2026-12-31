## Review — GH-518 (round 1)

**Change set reviewed:** all uncommitted work in the package worktree against `f4724e5`: `tests/unit/test_ui_language_consistency.py`, `tests/verify-baseline.json`, `docs/known-issues.md`, `docs/features/README.md`, `docs/import-manifest.json`, and untracked `docs/features/GH-518.md`. No production files changed. This is a read-only inspection; test results below are the coordinator's supplied evidence, not runs I performed.

### Satisfied criteria (grouped by shared evidence)

**Root cause, test intent, assertions, conventions**
- `ToastLanguageTest._handler_messages` now uses the existing `_backend_language(lang, cls.state_dirs[lang], workspace=cls.root)` helper (`_FakePaths`, which supplies `workspace`, `state`, `__getattr__`, etc.) instead of patching `vibe_paths.current` with a `SimpleNamespace(runtime=...)` lacking `workspace`. `setUpClass` creates `cls.root/proj/.vibe` so production `vibe_projects.project_map()` / `vibe.ppath("proj")` resolves a real project directory and `read_scripts` returns no placeholders, producing the intended `verify_not_configured` toast.
- Only the fixture seam changed; all `ToastLanguageTest` assertions and `test_toast_messages_render_in_the_ui_language` (including `assert_language` checks and the expected key set) are untouched. `types` remains used elsewhere in the module, `unittest`/`mock.patch.object` style and indentation match surrounding code. No production code needed changing.
- Supplied red/green evidence: red `python3 -m unittest tests.unit.test_ui_language_consistency.ToastLanguageTest` failed in `setUpClass` with the ticket's `AttributeError` (0 tests run); after fix, targeted `ToastLanguageTest` 1 test OK and `python3 -m unittest tests.unit.test_ui_language_consistency` 57 tests OK.

**Baseline removal and known-issues resolution**
- Per `docs/verification-baselines.md` ("Remove an entry only after its module passes"), the single `head_of_vibe` entry for `tests.unit.test_ui_language_consistency` (`AttributeError`, `sha256:1769544f…`) was removed after the module went green; `min_tests` (2500) and all other entries are unchanged.
- The resolved "ToastLanguageTest setUpClass fails on origin/dev after GH-423 (pre-existing)" section was removed from `docs/known-issues.md`, leaving the file clean. No live references to the retired signature remain outside historical evidence.

**Documentation, manifest, and hygiene**
- `docs/features/GH-518.md` accurately records the fix, baseline/known-issues retirement, and verification table; `docs/features/README.md` links it with an accurate summary.
- The `docs/import-manifest.json` GH-518 entry follows the existing work-package format and file list; the changed files are not in the manifest's `files` hash table, so "no sizes/SHA-256 changed" is accurate.
- No secrets, hostnames, IP addresses, or private paths appear in the diff or new doc.

**Supplied gate evidence**
- `bash scripts/verify.sh quick` Exit 0 (143 manifest files, syntax, no secrets), `bash scripts/verify.sh package` Exit 0, and final `bash scripts/verify.sh full` Exit 0 `BASELINE-OK`: `VERIFY_RESULT: mode=full tests=4768 failed_modules=1 baseline_ok=1 env=head_of_vibe`, with `tests.unit.test_ui_language_consistency` 57 tests OK and only the pre-existing baseline-known `tests.unit.test_run_autostop` failing under parallel load. An earlier full run on the code+baseline state was fully green (`failed_modules=0`). This satisfies the ticket's verification requirement.

### Optional suggestions (Minor, non-blocking)
1. `docs/features/GH-518.md` is written in German, whereas `AGENTS.md` specifies English documentation and recent feature records (GH-515/516/517) are English. The orchestrator may translate the wording without changing meaning.
2. For extra robustness against `vibe_projects.project_map()`'s 2-second cache, `setUpClass` could call `vibe_projects.refresh()` after creating `proj/.vibe`; observed runs are green, so this is only hardening.

Verdict: PASS
