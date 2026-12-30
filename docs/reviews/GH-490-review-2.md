## Re-Review — GH-490 (Round 2, follow-up to Round 1)

**Reviewed change set:** same uncommitted worktree on `feature/m0p/gh-490` vs. `6818c5a`; incremental changes since Round 1 are in `src/vibe/vibe_setup_opencode.py`, `docs/features/GH-490.md`, `docs/features/current/ui-shell.md`, `docs/import-manifest.json`, and `tests/unit/test_setup_opencode.py` (`git status --short` also shows the coordinator-saved `docs/reviews/GH-490-review-1.md`; no foreign file changes). Read-only review; supplied checks were not re-executed.

### Round-1 blocker resolved

**Medium — GH-373 gate bypass in `select_model` / `_check_key_model`:** FIXED and now consistently enforced.
- `_action_select_model` (`src/vibe/vibe_setup_opencode.py:1787-1807`) reads the local key-check file, uses `_gated_connected_providers(auth, vault, key_check)` and `_blocked_keyless_provider(vault, matching_check)`, and builds `_models_view` from that gated set — matching `_access_view` (`:1122-1132`) and `_action_test_request` (`:1936-1961`). Because `_gated_connected_providers` computes `matching_check` only when `selected and vault.get("available")` (same condition as `source == "vault"` in `_access_view`), the vault-only scope of the GH-373 gate is preserved; no OAuth/keyless source is over-gated. Only a local file read was added — no probe, install, or catalog call was introduced (GH-336 contract kept).
- `_check_key_model` (`:2003-2015`) no longer passes a keyless set, so `check_key` cannot use a keyless free model as its probe model or turn a key verdict into `ok` via keyless access.
- `model_warning` (`:1382-1408`) is intentionally unchanged per its documented snapshot+auth-only contract; the gate is enforced in `state`, `select_model`, and `test_request`, as now stated in `docs/features/current/ui-shell.md` and `docs/features/GH-490.md`.
- Gate test `test_matching_non_ok_key_check_blocks_the_keyless_free_model_everywhere` (`tests/unit/test_setup_opencode.py:1025-1097`) exercises `rejected`/`pending`/`unchecked` across state D, `access.connected`/`keyless` false, row `provider_not_connected`, `select_model` → `model_not_usable` with `apply_model` never called, and `test_request` → `not_connected` with runner never called; supplied red evidence showed 3 × `SetupOpenCodeError not raised` before the fix. Counter-probe `test_keyless_free_model_stays_usable_without_a_matching_non_ok_record` (`:1099-1160`) confirms no-record and matching-`ok` still allow selection and a test request. `test_check_key_does_not_use_the_keyless_free_model_as_probe_model` (`:1230-1280`) asserts `unchecked`/`no_model` in response and on disk with no runner call.

### Round-1 Minor resolved

**Minor — stale models cache in states A/B/X:** FIXED without changing other states.
- `_access_view` gained `allow_keyless=True` (`:1084-1085`, `:1127-1132`); `state()` computes `cli_usable` from already-read `harness["error"]` and `probe["status"] in ("ready", "assumed")` with a version, and passes `allow_keyless=cli_usable` (`:1437-1447`). No extra CLI call. States A/B/X now never report `access.keyless`/`connected` from a cached keyless model, so the UI's state-A "choose it below" wording cannot appear without the F/C free path; all other state derivations and auth/vault-based connections are unchanged.
- `test_keyless_free_model_does_not_open_access_without_a_usable_cli` (`tests/unit/test_setup_opencode.py:1162-1208`) covers probe `missing` → A and harness error → X with a cached keyless model; `test_access_is_connected_via_a_keyless_free_model` remains the ready-CLI counter-probe. Supplied red simulation confirmed these tests fail for the intended reason when the guard is removed.

### Evidence and remaining notes

Supplied final checks: `test_setup_opencode` 151 OK, `test_setup_vibe_agent`/`test_setup_opencode_api` 37 OK, `test_setup_i18n`/`test_i18n_coverage` 38 OK, 3 GH-490 browser tests + `KeyCheckAfterSaveUITest` 4 + `ProviderModelCheckUITest` 2 OK, `verify.sh quick` exit 0 (142 manifest files, syntax, secrets), `check-import-manifest.py` exit 0. `verify.sh full` (exit 7, 10 baseline-matched failing modules) predates the local production fix and was not rerun; per project guidance this is acceptable for a narrow fix verified by the affected focused modules, and it is recorded as an evidence boundary rather than a defect.

Minor optional suggestions (non-blocking):
- `docs/features/GH-490.md:49` still says "149 tests OK", while the final `test_setup_opencode` run has 151; the full-run row (`:48`) likewise describes the Round-1 pre-fix run. Worth refreshing to match final evidence.
- `_action_select_model` and `_action_test_request` do not apply `state()`'s `cli_usable` guard (by design they avoid probe calls); with a stale cache and missing CLI, a direct API call can still write/attempt a keyless model that `state()` marks unusable, but no access is granted and no real model call can succeed.

All acceptance criteria from Round 1 remain supported, and no Critical, High, or Medium finding remains.

Verdict: PASS
