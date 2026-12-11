# Review report — GH-314 (Save button for API key not working)

## Summary

The complete change set against `086ec8e` was inspected: 9 modified tracked files plus the new untracked `docs/features/GH-314.md` (verified via `git status`, `git diff`, and file reads). The fix correctly addresses the described root cause: a fresh install had no vault key and no code path that ever created one, leaving `vault.available == false` and the Save button permanently disabled. The change introduces a first-run bootstrap (`ensure_vault_key`), threads `state_dir` through all vault-key lookups, adds the `create_vault_key` setup action and a UI button with DE/EN strings, and adds unit plus browser coverage. The backend refusal-to-orphan logic, sandbox boundary, secret handling, and test design are sound. No blocking, major, or medium defects found.

**Finding counts:** blocker 0 · major 0 · minor 3 (non-blocking suggestions).

## Acceptance criteria

| Criterion | Status | Location / evidence |
|---|---|---|
| Ticket bug fixed: Save button becomes usable after creating a key | **PASS** | `bin/web/nova-setup.js:1432` (Save disabled when `!vault.available`), `:1495-1504` (button in missing-key note), `:1921-1928` (`createVaultKey`), `:1676` (note rendering). Backend: `src/vibe/vibe_setup_opencode.py:382-383`, `:863-880`, `:1019-1027`. Browser test `tests/browser/test_setup_ui.py:1024-1085` exercises disabled → create → enabled → save → state E. |
| Vault key lookup order and refusal-to-orphan logic | **PASS** | `vibe_keys.py:362-391` (env → file → keyring), `:331-359` (`ensure_vault_key`: reuse existing; refuse if `_read_vault(...)["entries"]` non-empty; new keyring entry else local file). Unit evidence: `tests/unit/test_keys.py` `TestVaultKeyBootstrap` (env precedence, reuse, refusal, keyring path). |
| Secret handling (no plaintext secrets in state/responses/logs/tests) | **PASS** | `_success` returns only `{"source": ...}` (`vibe_setup_opencode.py:880`); `_short`/`_redact_secrets` on error text (`:107-117`, `:873`); `subprocess.run(..., input=secret, capture_output=True)` never logs the secret (`vibe_keys.py:324-328`); lookup uses `stdin=DEVNULL` (`:266-270`). Tests assemble secrets from parts and assert absence from `keys.json` and responses (`test_setup_opencode.py:41`, `:654`; `test_setup_ui.py:1080-1083`). `vault.key` holds a base64 key by design — it is the bootstrap secret, protected 0600. |
| Atomic 0600 file write | **PASS (with minor suggestion)** | `vibe_keys.py:288-292` uses `write_text_atomic` (`vibe_packages.py:182-188`, temp + `os.replace`) then `os.chmod(0600)`. Unit test asserts `stat.S_IMODE(...) == 0o600` (`test_keys.py:515`). |
| Sandbox boundary: explicit `environ` without runner must not spawn processes | **PASS** | `vault_key` guards before keyring branch (`vibe_keys.py:377-378`); `_keyring_store_available` returns False for `environ is not None and runner is None` (`:295-305`); `_store_keyring_key` only reached when that guard passes (`:352-358`). Tests pass `environ={}` and no runner deterministically (`test_keys.py`, browser fake `secret-tool`). |
| Setup action wiring and UI enable/disable logic | **PASS** | Action registered in `_ACTIONS` and dispatched by `vibe_web.py:2577-2588`; fresh state recomputed in `_success`, so `vault.available` flips to true and the re-render enables Save (`openCodePost` success path `:1857-1866`, `createVaultKey` re-render `:1926`). i18n mappings present in both DE/EN tables (`:3180`, `:3458`) and `vault_key_error` mapped (`:110`). |
| Test quality (would fail for the intended reason before the fix) | **PASS (with minor suggestion)** | New `vault_key(state_dir=...)` calls raise `TypeError` on old code; `ensure_vault_key` and `create_vault_key` are new symbols/actions, so the unit and browser tests necessarily fail pre-fix. Refusal-to-orphan and env-precedence have dedicated cases. |
| Documentation accuracy | **PASS** | `docs/features/AP23.md`, `docs/handbuch.md`, `docs/features/GH-314.md`, `docs/import-manifest.json` all match the implemented order and behavior. Required Trillium page exists (note `jm4dlMdHa8OU`, German, scope + how-to). |

## Verification evidence

Supplied by the orchestrator (not re-run by me, per read-only role): `verify.sh quick` exit 0; focused unit run 84 OK; `verify.sh full` exit 0 / `BASELINE-OK` (3940 tests, only the 4 known-baseline modules red); `ruff format --check` and `ruff check` clean; `node --check` OK; import-manifest check OK (133 files match).

Independently observed by me: full diff and untracked file read; web dispatch path, dep defaults, UI disable/render logic, and sandbox guards read directly; Trillium page read; checked that the browser test prepends a fake `secret-tool` (exit 1) to PATH and removes `VIBE_KEYS_VAULT_KEY`, making the file fallback deterministic.

## Findings

**Required fixes:** none.

**Optional suggestions (minor, non-blocking):**

1. **Weak assertion in `tests/unit/test_setup_opencode.py:643-655`.** `_payload(result)["vault"]["available"]` is computed through the default mocked `vault_key` (`lambda: b"v"*32` in `_deps()`), so that assertion would be true even if bootstrap wrote nothing. The later `add_key` call with `vault_key=None` (real dep) is the meaningful check and does catch a missing/misplaced key file. Suggest overriding `vault_key=None` on the `create_vault_key` action call too, so the availability assertion exercises the bootstrap directly.

2. **`_write_file_key` (`src/vibe/vibe_keys.py:288-292`)** sets 0600 only after `os.replace`, and does not best-effort chmod the parent to 0700 (unlike `_write_private_json` at `:423-434`). There is a brief umask-permission window for `vault.key.tmp`/`vault.key`. This mirrors the pre-existing pattern used for `keys.json` and `selected.json`, so it is not a regression; aligning with `_write_private_json` or hardening `write_text_atomic` would be a defense-in-depth improvement.

3. **UI error detail (`bin/web/nova-setup.js:110, 1272-1280`).** `NV_OPENCODE_ERRORS.vault_key_error` maps to a generic string, so the backend's actionable refusal message (naming `VIBE_KEYS_VAULT_KEY`) is not shown when a user has existing entries but no key. The missing-key note still mentions the env var/keyring, so users have context; surfacing `error.message` for this code would be clearer.

## Verification limits

I did not execute tests or checks (read-only review); all test results are supplied evidence. `node --check`, `ruff`, `verify.sh package`, and `py_compile` are only claimed in `docs/features/GH-314.md` and were not independently reproduced here (shell execution of arbitrary commands was unavailable in this session). The review covers exactly the worktree diff from `086ec8e` plus `docs/features/GH-314.md`; no unrelated baseline failures were considered.

Verdict: PASS
