# Independent Review — GH-357

## Summary

The work package adds a credential sync to the model-refresh path so that a selected vault provider (e.g. `opencode-go`) is written into opencode's auth configuration before `opencode models --standalone` is re-read. This directly addresses the documented root cause (the key only ever reached opencode during an agent run and was removed afterwards). I inspected the complete supplied change set against the start-state baseline. All acceptance criteria are supported; no Critical, High, or Medium findings remain.

Finding counts: Critical 0 · High 0 · Medium 0 · Minor 2 (optional suggestions).

## Acceptance criteria

**1. Fix actually restores provider models after a refresh, without an agent run — PASS**
- `src/vibe/vibe_models.py:1120-1136` adds `_sync_selected_key(state_dir)`; `:1155-1164` calls it before `vibe_harness.list_models(...)` from `models_refresh()`.
- `vibe_keys.sync()` (`src/vibe/vibe_keys.py:772-811`) writes `data[entry["provider"]] = {"type":"api", ...}` to the default auth path; `vibe_opencode.list_models()` (`vibe_opencode.py:178-198`) runs `opencode models --standalone` in a fresh process with inherited environment (`vibe_opencode.py:151-155`), so it re-reads the newly written auth.json. Sync path and harness path align (`vibe_keys.py:49,635-640` vs. no `XDG_DATA_HOME` override in `vibe_paths.py`).
- `state_dir` is correct: `vibe_paths.current().state` defaults to `<install>/_toolchain` (`vibe_paths.py:497-501`), where the vault lives.
- Verification evidence (supplied): `ModelsRefreshKeySyncTest` RED before fix (7 failures), GREEN after (7 pass); `test_refresh_calls_sync_selected_key_before_listing_models` asserts `["sync_selected_key","list_models"]` ordering and that `opencode-go/test-modell` reaches the cache. Existing `ModelsRefreshContractTest`/`ModelsRefreshScheduleTest` (14 tests) still pass.

**2. Ticket's `bin/vibe_keys.py` demand correctly resolved for current layout — PASS**
- `scripts/setup-vibe.py:42-46` `LAUNCHER_FILES` = `vibe`, `vibe-run.sh`, `vibe-web.py` only; `:47-56` `PACKAGE_FILES` includes `vibe_keys.py`; no `bin/*.py` program layout exists.
- Runner resolves `config.bin_dir = <install>/src/vibe` (`tests/unit/test_runner_config_layers.py:819-822`, `vibe_runner.py:3081`) and checks `os.path.join(config.bin_dir, "vibe_keys.py")` at `vibe_runner.py:1507,1665` — i.e. the `src/vibe` module, not a literal `bin/` shim. Fresh-install tests assert every `PACKAGE_FILES` module is copied (`test_setup_vibe.py:530-540`, `test_install_lifecycle.py:286-309`).
- The fix is in-process and independent of the runner path, so it is robust to the older runner generation described in the ticket. Feature doc `docs/features/GH-357.md:21-28` records this reasoning accurately.

**3. Robustness / error handling / secrets / no weakening — PASS**
- `_sync_selected_key` catches import failures (`:1128-1131`) and sync exceptions (`:1132-1135`), returning `(False, reason)`; `models_refresh` double-guards the helper (`:1155-1158`) and appends `Key-Sync: <message>` to `errors` while continuing (`:1159-1160`). No-selection is a silent no-op via `vibe_keys.sync` (`vibe_keys.py:790-792`).
- Messages contain only provider/path/reason strings, never the secret (`vibe_keys.py:804`); tests use fake secrets and markers. Supplied evidence: `check-no-secrets.py` passed as part of `verify.sh quick` (exit 0).
- Baseline comparison of `src/vibe/vibe_models.py` confirms the only source changes are `import importlib`, the helper, and the guarded call; all pre-existing refresh logic and docstring ("import reads no files") are intact.

**4. Test quality — PASS**
- `tests/unit/test_settings.py:1623-1805` adds 7 tests with real assertions: call order, state-dir argument, `Key-Sync:` error aggregation into `partial`/`message`, no-selection no-op (including "writes nothing"), sync-exception swallowed into `(False, reason)`, missing-module handling, and unexpected helper exception contained by `models_refresh`.
- Isolated temp HOME/state fixtures; external harness and models.dev are patched; no real credentials, network, or charges. Baseline source lacked the helper (confirming the RED reason). No existing checks were removed or weakened (`create=True` is used deliberately so pre-fix runs fail on the contract, not on patch setup).

**5. Manifest / documentation accuracy and verification deviation — PASS**
- `docs/import-manifest.json:3-12` has a well-formed `GH-357` change entry listing the three shipped/doc files; `:3497-3501` records bytes `53170` and sha256 `aca5a66d…` for `src/vibe/vibe_models.py`, matching the supplied change summary. Supplied evidence: `check-import-manifest.py` (in `VERIFY_QUICK`) passed with exit 0.
- `docs/features/current/agents-models.md:145-149` and `docs/features/GH-357.md` accurately describe behavior, installation note, and limitations. The `full`-verification deviation is documented transparently (`GH-357.md:38-47`): flagless `full` exits 6 because `.vibe/project.env` (verified here: no `VERIFY_TESTS`/`VERIFY_ENV`) lacks runner-owned config; the authorized flagged run was `BASELINE-OK` (4043 tests, 122/123 modules; only baselined `tests.unit.test_bazzite_starter` failing).

## Required fixes

None.

## Optional suggestions (non-blocking)

1. **Minor** — `docs/features/current/agents-models.md`: the new behavior is documented inline at line 146, but `GH-357` is not added to the "Records" list (lines 265-282). Adding a one-line record would keep that section consistent with other tickets.
2. **Minor** — The helper hardcodes harness `"opencode"` (`vibe_models.py:1133`), which is correct for this ticket (and the only harness `vibe_keys.sync` supports, `vibe_keys.py:50`), and the default auth-path assumption is documented as a limitation (`GH-357.md:49-53`). A future integration check with a real `opencode models --standalone` invocation would close the remaining observational gap; this is not required by the project's unit-test-based verification method.

## Reviewed revision and limits

- Reviewed change set vs. starting commit `0012cb6`: the five supplied files (`src/vibe/vibe_models.py`, `tests/unit/test_settings.py`, `docs/features/current/agents-models.md`, `docs/import-manifest.json`, `docs/features/GH-357.md`). Source files were compared directly against the `<worktree>-baseline` start-state copy; the baseline test file had been updated by the tester for the RED run, so test diffs were assessed from the supplied change set and current contents rather than that baseline.
- **Verification limits:** Shell/Git execution was denied in this reviewer session, so I could not independently run `git diff/status`, recompute the manifest sha256/byte count, or rerun tests. RED/GREEN, `quick`/`package` exit 0, and the flagged `full` `BASELINE-OK` result are supplied check output from the tester/coordinator, not my own results; my own verification was read-only inspection of files and the baseline source comparison. No real opencode binary, credential, or network call was involved in the supplied verification.

Verdict: PASS
