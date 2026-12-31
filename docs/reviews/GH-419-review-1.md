# Independent review — GH-419 (round 1)

**Scope:** working-tree change set of the GH-419 package against start commit `e47f088` (worktree `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-419-yt2fh6bw`), including the new `docs/features/GH-419.md`.
**Session limit:** this session has no shell/git tool (only file read/search), so I could not produce a real `git diff`, run tests or recompute manifest hashes. I compared the changed files against the untouched baseline copy (`…-baseline`) by reading both versions; all test/check results below are supplied evidence, not my own runs.

## Findings

### Critical

None.

### High

1. **The model cache is not invalidated after a store sync, so `check_key` can still hit the "no usable model" deadlock.**
   - `src/vibe/vibe_setup_opencode.py:1519-1547` (`_check_key_model`) reads the model list through `_read_models_state` (`:1011-1019`), which uses `vibe_models.models_state` (`:517`). `src/vibe/vibe_models.py:943-956` returns `<state>/models-cache.json` unconditionally when it exists; only `models_refresh()` (`:1139`) rewrites it, and that runs at dashboard start (`src/vibe/vibe_web.py:4699`) or on the 24 h scheduler (`vibe_models.py:1250-1268`). `vibe_keys.sync` (`src/vibe/vibe_keys.py:960-1015`) registers the credential but does not touch the cache.
   - Consequence: when a key is saved/selected during a running dashboard, the cache written at startup (without that provider's models, because OpenCode lists no models without a credential) still lacks them. `_check_key_model` then returns `""`, `check_key` stores `unchecked/no_model` (`vibe_setup_opencode.py:1607-1615`), the GH-373 gate discards the provider (`:871-882`), and `vibe_setup_vibe_agent.models` continues to show "Keine nutzbaren Modelle" (`src/vibe/vibe_setup_vibe_agent.py:99-110`). That is the ticket's second main symptom. `docs/features/GH-419.md:47-49` claims the deadlock is removed.
   - Why it matters: the automatic check after save does not deliver the promised result; the user still needs the models view's "Aktualisieren" (`bin/web/nova-models.js:82-84`) and then another key selection to get an `ok` check. The API fake cannot catch this because its `opencode models` lists models regardless of credentials (`tests/unit/test_setup_opencode_api.py:82-84`).
   - Suggested correction: after a successful store sync, force a model refresh (or read the live harness list in `_check_key_model`), and add a test where the cached list lacks the provider.

2. **`--keep-store` does not cover the server credential reset, so the registration it is supposed to keep can be deleted again.**
   - `src/vibe/vibe_keys.py:1033-1035` skips the CLI logout under `keep_store`, but `:1048-1053` still runs `_reset_server_credentials` whenever `server_url` is set; that function deletes every credential with matching `integrationID` and `label == "vibe"` (`:759-788`). The runner passes the server URL to the post-run `sync --reset --keep-store` (`src/vibe/vibe_runner.py:1684-1699`, `_key_sync_server_args` `:1475-1499`).
   - `docs/features/GH-290.md:53-60` documents that `POST /api/credential` is the real write path into `opencode.db`, i.e. the same store where `auth import` places its `label: "vibe"` credential. When the server operates on the host store (sandbox off, or the shared host server) the reset therefore removes exactly the credential `keep_store` was meant to preserve; with the sandboxed private server the reset only hits the sandbox copy. `docs/OPENCODE.md:58` and `docs/handbuch.md:231` claim the registration survives a run.
   - Why it matters: after a run the setup panel can show the provider disconnected and hide its models again. No test covers `keep_store` together with a server URL (`tests/unit/test_keys.py:1026-1052` uses no server).
   - Suggested correction: skip (or provider-scope and prove) the server reset under `keep_store`, and add a test; or prove that the server list cannot contain CLI-imported credentials.

### Low

3. **A successful `check_key` leaves the legacy plaintext copies on disk.** `_action_check_key` (`src/vibe/vibe_setup_opencode.py:1617-1638`) no longer resets, so the `auth.json` provider entry and `<state>/selected.json` (base64 secret, 0600) stay indefinitely after a check, although the store registration alone is what must persist. `sync_reset(..., keep_store=True)` (`src/vibe/vibe_keys.py:1033-1046`) already provides cleanup without unregistering; the module docstring still promises least privilege "for the duration of an agent run" (`vibe_keys.py:9`) while `:18-29` describes the persistent store. Consider cleaning auth.json/session after the check with `keep_store=True`, or documenting the deliberate retention.

4. **`remove_entry` silently swallows store-unregister failures.** `src/vibe/vibe_keys.py:641-645` ignores the `(ok, removed)` result and catches every exception, then returns "Eintrag entfernt". `docs/features/GH-419.md:36-38` says the provider is unregistered. A user who removes a compromised key may believe OpenCode no longer has it. `tests/unit/test_keys.py:1112-1127` pins the silent success. Suggest returning a warning in the message when the logout fails.

5. **The "store unsupported" hint never reaches the UI.** `src/vibe/vibe_keys.py:999-1004` returns `ok=True` with a hint, but `bin/web/nova-setup.js:2961-2968` only surfaces `sync.message` when `sync.ok === false`. A user on an OpenCode version whose import detection fails sees "Schlüssel gespeichert." without the hint. Either render the hint for `ok=true` or return a separate warning field.

6. **`not_connected` has no DE/EN mapping.** The new backend code `src/vibe/vibe_setup_opencode.py:1502-1507` is not in `NV_OPENCODE_ERRORS` (`bin/web/nova-setup.js:120-132`); `openCodeErrorMessage` (`:1814-1826`) falls back to the German server message, which `bt()` does not translate. Add the pair or accept the mixed-language message explicitly.

7. **The backend `test_request` guard ignores the GH-373 key-check gate.** `vibe_setup_opencode.py:1501-1502` uses `_connected_providers` (auth list only), whereas `_access_view` additionally discards the provider on a matching non-`ok` check record (`:871-882`). The frontend guard uses the gated state, so the API can still launch a (consented, possibly paid) probe for a key already known to be rejected. Align the backend guard with the gated set.

8. **Doc contradictions.**
   - `docs/features/current/ui-shell.md:52-53` and `:94-96` still imply that `ok` alone connects the vault provider; since GH-419, `opencode auth list` must also report it. The living doc is not part of the change set.
   - `docs/features/GH-419.md:21-23` says the secret never appears "in a file" while `sync` writes it to `auth.json` (`src/vibe/vibe_keys.py:990-993`); the sentence should say "not written to a file by the import path".
   - `docs/known-issues.md:166-173` marks the unproven real-key path (finding (c)) as resolved while the same section and `GH-419.md:133-134` state that no real provider call is run; "mechanism addressed, real-key path still unproven" would be honest.
   - `docs/features/GH-419.md:99-103` says the "6 von 6" symptom disappeared with usable models, but `src/vibe/vibe_setup.py:280-292` marks the OpenCode step done from the binary alone and `:318-330` marks the Vibe-agent step done from a configured model, not from usability. The symptom can still occur.
   - `docs/features/GH-419.md:107-122` omits the `verify.sh quick`/`package` results even though they ran green; the delivery record should carry them like other feature records.

### Nit

9. `--keep-store` is accepted on plain `sync` (without `--reset`) and silently ignored (`src/vibe/vibe_keys.py:1101-1107`); restrict it to the reset case or document the no-op.
10. `KEY_SYNC_RESET_DEPS` is a leftover in `tests/unit/test_setup_opencode.py:62-65` and `:2100`; the production dependency no longer exists (`src/vibe/vibe_setup_opencode.py:540-543`).
11. The browser test dropped the broad `assertNotIn(badge, panel_text)` (`tests/browser/test_setup_ui.py:3336-3345`; baseline `:3122-3123`). The precise `data-nv-opencode-setup-badge='connected'` assertion remains, but the removed text check was not replaced one-for-one.
12. No direct unit test covers `vibe_opencode.run_command` with text `stdin` in the isolated process group (`tests/unit/test_opencode_adapter.py:298-310` covers `DEVNULL` only); coverage is indirect through the API fake. No test covers `keep_store` with a server URL or the HTTP `not_connected` response.
13. `openCodeSyncWarning` returns text produced by `bt()` (`bin/web/nova-setup.js:2961-2968`), so a warning is not retranslated on a language switch.
14. `vibe_keys._store_import` sends a `ensure_ascii=False` payload through text-mode stdin (`src/vibe/vibe_keys.py:923`, `src/vibe/vibe_opencode.py:205-213`); under a non-UTF-8 locale a non-ASCII key could raise `UnicodeEncodeError` and be reported as a failed import. API keys are usually ASCII, so this is theoretical.

## Verified clean

- **Sync/verify/fallback order:** `_store_supports_import` (help content, not exit code) → remove all `label == "vibe"` credentials → import with a fresh id → verify by a second list (`vibe_keys.py:796-957`). A successful store sync skips the server (`:997-998`); the server runs only for unsupported/failed store with a URL (`:1005-1015`); unsupported without URL stays `ok` with hint (`:999-1004`). Repeated syncs converge to one Vibe credential because removal precedes each import.
- **Secret handling:** the secret is never placed in argv; it reaches the child only as stdin JSON (`vibe_keys.py:909-929`), import output is discarded, messages contain only provider/path/status, and the test fakes store only integration/id/label. No secret appears in `key_check.json`, responses or logs in the reviewed code.
- **Permissions:** `auth.json`, session file, `key_check.json` and vault writes go through `_write_private_json` with 0600 (`vibe_keys.py:474-480`, `vibe_setup_opencode.py:587-596`).
- **`run_command` backward compatibility:** `stdin` values that are not `str`/`bytes` (e.g. `DEVNULL`, file objects) keep the previous pass-through semantics; text input is used via `input=` in both the normal and process-group paths (`vibe_opencode.py:183-229`).
- **Vault shortcut removal:** `_connected_providers` now returns only auth-list providers (`vibe_setup_opencode.py:830-832`); the GH-373 gate is preserved (`:871-882`). `test_request` checks consent → model → connection in that order (`:1493-1507`).
- **OAuth flag:** derived only from JSON connection `method == "oauth"`; plain text or unknown methods never mark a row OAuth (`vibe_setup_opencode.py:429-476`, `:816-821`).
- **Frontend:** the consent guard exists only in the F branch and blocks with the existing reason text (`bin/web/nova-setup.js:2408-2421`, `:2570-2583`); the sync warning is a visible `role="status"` element plus toast (`:1865-1872`, `:2961-2996`); the new string is registered in both EN and DE dictionaries (`:5220`, `:5644`).
- **Tests:** no baseline test case was deleted; the renamed/inverted check-key cases (`…resets_after_it` → `…does_not_reset_after_it`, `…vault_provider_stays_connected` → `…reported_provider_stays_connected`) follow the new contract and still assert the old contract's opposite explicitly. The fakes are stateful and assert real payload/argv/store contents, not just call counts.
- **Manifest:** the GH-419 entry lists all 15 changed files (`docs/import-manifest.json:3641-3661`), and every one of the five changed program files has a changed byte count and hash compared with the baseline manifest (`nova-setup.js` 282691→284654, `vibe_keys.py` 34256→42293, `vibe_opencode.py` 16284→16871, `vibe_runner.py` 170303→170335, `vibe_setup_opencode.py` 59673→61459).

## Could not verify

- **No git diff:** line-level completeness of the change set is based on the baseline-copy comparison and the supplied change list; I cannot prove no additional hunk exists.
- **No executable checks:** I could not run `python3 scripts/check-import-manifest.py`, the unittest suites, the browser suites, `ruff`, or `pylint`; byte counts and SHA-256 values were not recomputed. The green `quick`/`package` results and test counts are supplied evidence only.
- **No real OpenCode 2.6.7:** the actual behaviour of `auth import`/`auth list`, whether a running server sees CLI imports, and the WAL/seeding interaction with the sandbox DB are unverified here; findings 1 and 2 rest on the documented model cache and the documented same-store server API.
- **Browser baseline claim:** that the 10 failures + 1 error are identical on the baseline tree is the tester's evidence; I did not reproduce it.

Verdict: CHANGES REQUIRED
