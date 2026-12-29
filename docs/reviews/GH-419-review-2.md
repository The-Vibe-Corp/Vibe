# Independent review — GH-419 (round 2)

**Scope:** working-tree change set of GH-419 against start commit `e47f088` (worktree `vibe-GH-419-yt2fh6bw`, branch `feature/m0p/gh-419`), focusing on the fixes made after round 1. Round-1 report read first: `docs/reviews/GH-419-review-1.md`.
**Session limit:** this session again has no shell/git tool (file read/search only). I could not run `git diff`, the test suites, `scripts/verify.sh`, `ruff`, or recompute SHA-256. I compared the current files with the untouched baseline copy (`…-baseline`) and checked the supplied evidence against the files where possible. All test/check results below are supplied evidence unless stated otherwise.

## Round-1 findings: status

| # | Status | Evidence in the current tree |
|--------|------------------------------|-----------------------------------------------------|
| High 1 (stale model cache) | **Resolved** | `_resolve_deps` now defaults the seam: `src/vibe/vibe_setup_opencode.py:517-520` (`deps.setdefault("models_refresh", vibe_models.models_refresh)`). `_run_models_refresh` (`:1602-1611`) calls it and swallows errors. `check_key` calls it after an ok sync and **before** the model pick: `:1652-1653` (`_run_models_refresh` → `_check_key_model`). `add_key`/`select_key` call it only when `sync.get("ok")`: `:1346-1349`, `:1388-1391`. Tests: `tests/unit/test_setup_opencode.py:2661-2904` (`ModelsRefreshAfterSyncTest`, 8 cases). The real deadlock is reproduced at `:2714-2749`: `models_state` only contains the provider *after* `refresh.calls`, and the test asserts `["sync","refresh","run"]`, `result == "ok"` and the stored `ok`. `:2789-2810` proves the default seam. Refresh runs synchronously before the pick (`vibe_models.models_refresh` writes the cache, `src/vibe/vibe_models.py:1139-1198`). |
| High 2 (`keep_store` vs server reset) | **Resolved** | `src/vibe/vibe_keys.py:1053-1056`: under `keep_store` the function returns before `_reset_server_credentials`. The CLI store logout was already skipped at `:1038-1040`. `_reset_server_credentials` has exactly one production call site (`:1058`, verified by repo-wide grep), so no path in `sync_reset` bypasses the guard; the CLI passes `keep_store` through at `:1120-1127`. Tests: `tests/unit/test_keys.py:1054-1089` (server request recorder, asserts `calls == []`, no CLI logout, store credential kept, auth.json/session still cleaned) and the unchanged-behaviour counterpart `:1091+` (`keep_store=False` still GETs and DELETEs). |
| Low 3 (legacy copies after check) | **Deliberately not done** | `_action_check_key` (`vibe_setup_opencode.py:1614-1684`) still leaves `auth.json`/`selected.json` after a check. `vibe_keys.py:8-9` still says the secret stays in the harness "nur für die Dauer eines Agentenlaufs", contradicted by `:18-29`. Not a blocker; the files are 0600 and the runner cleanup removes them. |
| Low 4 (`remove_entry` swallows failures) | **Addressed** | `vibe_keys.py:642-651` appends `"; Achtung: OpenCode meldet den Anbieter noch nicht ab"` when the unregister fails. Tests pin both sides: `test_keys.py:1167-1192` (success message unchanged) and `:1194-1223` (warning). Residual nuance: on an old OpenCode without the JSON auth list, `_store_list` returns `None` (`vibe_keys.py:897-899`), so the warning also appears when nothing was ever registered in the store. Acceptable. |
| Low 5 (`ok=true` hint not rendered) | **Deliberately not done** | `bin/web/nova-setup.js:2990-2997` (`openCodeSyncWarning`) still only handles `sync.ok !== false`; the backend hint at `vibe_keys.py:1004-1009` is `ok=True`. Not a blocker. |
| Low 6 (`not_connected` i18n) | **Addressed** | `nova-setup.js:131` adds `not_connected` to `NV_OPENCODE_ERRORS`; the German source text is registered in EN at `:5256` and DE at `:5680`. Test: `tests/unit/test_setup_i18n.py:388-423` (asserts code present, DE identity, non-empty distinct EN). |
| Low 7 (test_request gate) | **Addressed** | Extracted `_matching_key_check`/`_gated_connected_providers` (`vibe_setup_opencode.py:838-866`), used by `_access_view` at `:905-907` and by `_action_test_request` at `:1531-1540`. The gate condition (`selected and vault.get("available")`, name **and** provider match, discard only the vault provider) mirrors `_access_view`; the latter additionally clears the displayed check when source != vault (`:906-907`), which cannot change `connected` because source is `vault` exactly when the gate applies. Tests: `test_setup_opencode.py:1308-1435` (rejected/pending/unchecked → 400 `not_connected`, no probe; ok/absent/non-matching/other-provider still probes; guard precedence). |
| Low 8 (doc contradictions) | **Addressed** | `docs/features/GH-419.md:21-25` scopes the secret claim to the import path; `:121-129` rewrites the "6 von 6" decision honestly (overview semantics unchanged, panel A–F authoritative); `:131-147` carries the verification table; `docs/known-issues.md:164-174` now says "addressed at the mechanism level … stays unproven against a live provider"; `docs/features/current/ui-shell.md:50-57` and `:94-102` state the auth-list-based connection. All four bullets plus the missing verification table are covered. |
| Nit 9 (`--keep-store` no-op on plain sync) | **Not done** | `vibe_keys.py:1095-1114` still adds the flag to both subcommands; `:1116-1129` ignores it without `--reset`. |
| Nit 10 (dead `KEY_SYNC_RESET_DEPS`) | **Resolved** | Gone from `tests/unit/test_setup_opencode.py`; only `KEY_CHECK_DEPS`/`KEY_SYNC_DEPS` remain (`:59-60`); the baseline still had `KEY_SYNC_RESET_DEPS` at `:62`. |
| Nit 11 (broad `assertNotIn(badge, panel_text)` dropped) | **Not done** | Current `tests/browser/test_setup_ui.py` has only the precise badge assertions at `:3345`/`:3386`; the baseline text check (`:3122`/`:3166`) was not replaced one-for-one. |
| Nit 12 (missing direct tests) | **Partially addressed** | `keep_store` + server URL is now covered (`test_keys.py:1054-1089`). Still missing: a direct `run_command` text-stdin unit test (`tests/unit/test_opencode_adapter.py:298-310` covers `DEVNULL` only) and an HTTP-level `not_connected` test. |
| Nit 13 (`openCodeSyncWarning` not retranslated) | **Not done** | `nova-setup.js:2990-2997` still returns `bt()` text that is stored in `opencodeFeedback.warning`. |
| Nit 14 (non-ASCII key + non-UTF-8 locale) | **Not done** | `vibe_keys.py:928` still uses `ensure_ascii=False`; the payload goes as `str` through text-mode stdin (`vibe_opencode.py:205-213`); the exception is swallowed by `_store_run` (`vibe_keys.py:801-809`) into a failed import. Theoretical. |

## Findings (new, this round)

### Critical
None.

### High
None. Both round-1 High findings are genuinely fixed (see above), not just papered over: the refresh runs before the model pick on the real dependency, and the `keep_store` guard sits before the only server-reset call site.

### Medium
None.

### Low
1. **The GH-419 manifest entry does not list every changed file.** `docs/import-manifest.json:3643-3660` lists 16 files but omits `tests/unit/test_setup_i18n.py` (which gained the new test at `:388-423`) and the review reports `docs/reviews/GH-419-review-1.md` / `-2.md`. Prior packages do list their review docs (e.g. GH-373 at `:242-243`, GH-372 at `:45-46`). The `files` section is correct for the program files, so the gate is unaffected; this is a documentation-completeness gap, not a functional one.
2. **Module docstring of `vibe_keys.py` still promises least privilege "for the duration of an agent run".** `src/vibe/vibe_keys.py:8-9` vs. the persistent store described at `:18-29` (round-1 finding 3, deliberately deferred). I still recommend fixing the sentence when the file is next touched.

### Nit
3. `docs/features/GH-419.md:155-158` says the round-1 review had "three smaller items; all five were fixed", but four smaller items were fixed (#4, #6, #7, #8). Wording only.
4. `src/vibe/vibe_setup_opencode.py:19-25` lists the injectable deps but omits the newly added `models_refresh()`.
5. No test covers the *default* `models_refresh` wiring for `add_key`/`select_key` (only `check_key` has `test_check_key_default_models_refresh_wiring_uses_vibe_models`, `test_setup_opencode.py:2789-2810`); the add/select tests inject the fake explicitly.
6. No unit test asserts that the `pending` record is written *before* the sync (an ordering regression would not fail a test). The order is directly visible in the code (`vibe_setup_opencode.py:1346-1347`, `:1388-1389`) and indirectly exercised by `test_check_key_without_consent_is_rejected` (`test_setup_opencode_api.py:440-459`, asserts D/pending after `add_key`).
7. `markProviderGuideDone()` on `ok` (`nova-setup.js:2867`) is an optimistic update; `refreshAfterKeyCheck` reloads the guides from the server immediately afterwards (`:2891-2906`), so the server's `return_state` wins. Only if `loadGuides` fails does the optimistic "done" persist until the next poll (`loadGuides` keeps the old object on error, `:1491-1494`). Harmless, but not nothing.
8. Pre-existing (not introduced here): `markProviderGuideDone()` is also called unconditionally after `add_key`/`select_key` (`nova-setup.js:3022`, `:3047`) while the record is `pending`, where `vibe_guides.return_state` would say `open/provider_key_unchecked` (`src/vibe/vibe_guides.py:496-497`). The following `loadGuides` corrects it; this is the same transient optimism as in round 1.

## The three browser-regression fixes: production fix or test appeasement?

- **A (loading line during the write POST): production fix.** `openCodePost` raises `opencodeModelsLoading` before the request for `add_key`/`select_key` (`nova-setup.js:2911-2917`) and clears it on the error and exception paths (`:2925`, `:2954`); `runKeyCheck`/`refreshAfterKeyCheck` clear it on every exit path (`:2853`, `:2883`, `:2897`), and `openCodeRefreshAfterWrite` (`:2773-2795`) keeps it up while a check is still active. The user gets immediate feedback while the POST now syncs and refreshes. The only uncleared path is a stale token right after the response (`:2922-2923`), which discards the page state anyway.
- **B (draft preservation): production fix.** `:3020-3021` clears `keyDraft`/input only when they still equal the submitted secret. That is the correct condition; baseline cleared unconditionally (`…-baseline/bin/web/nova-setup.js:2953-2954`). No test assertion was weakened for it.
- **C (pending before sync): production fix, consistent with GH-373.** The `pending` record is written before `sync`/refresh (`vibe_setup_opencode.py:1346-1347`, `:1388-1389`), so a concurrent GET cannot see the new provider as connected: `_gated_connected_providers` (`:850-866`) discards the vault provider for a matching non-`ok` record, and connection is auth-list-only (`:833-835`). If the pending record never receives a check, the state machine stays conservative: provider not connected, guide `open`/`provider_key_unchecked` (`vibe_guides.py:496-497`), and the next render auto-triggers the check once (`nova-setup.js:2803-2837`). This is exactly the baseline GH-373 rule the baseline enforced by writing pending and never checking server-side.
- **`markProviderGuideDone()` on `ok`:** it does not skip real guide validation. The card's state is recomputed server-side (`vibe_guides.py:486-507`) and `refreshAfterKeyCheck` reloads it right after the optimistic mark (`nova-setup.js:2898-2900`). It also matches the server outcome: an `ok` check implies a usable model of the provider, which implies the auth list reported it.

## Fixture change (`tests/browser/test_setup_ui.py:436`)

**Legitimate isolation, not a weakened test.** It unlinks `state_dir/models-cache.json` in `setUp`, exactly like the existing `keys.json`/`key_check.json`/`vault.key`/`teams.json` resets (`:432-435`). Since the product now writes the cache during `add_key`/`select_key` refresh, a leftover cache from a previous test would leak into the next. No test in the file seeds or asserts on that file (only reference is `:436`), and no assertion was changed. I could not reproduce the claimed red→green demonstration.

## Documentation accuracy

- `docs/features/GH-419.md` matches the code on every point I could check: pending-before-sync (`:51-53` vs. `vibe_setup_opencode.py:1346`), refresh ordering (`:54-59` vs. `:1652-1653`), `keep_store` covering the server reset (`:35-39` vs. `vibe_keys.py:1053-1056`), `test_request` gate (`:64-68` vs. `:1531-1540`), `remove_entry` warning (`:40-43` vs. `vibe_keys.py:649-651`).
- `docs/known-issues.md:164-174` is honest: (c) is now "mechanism addressed, real-key path still unproven", and (a), (b), (d), (e) remain open.
- `docs/features/current/ui-shell.md:50-57` and `:94-102` are consistent with auth-list-based connection and the gate.
- The review reference in `GH-419.md:158-159` points to `docs/reviews/GH-419-review-2.md`, i.e. this report; correct once saved.

## Secret handling and regressions

No new secret exposure in the changed paths. The store import still passes the secret only as a JSON stdin payload (`vibe_keys.py:914-934`), never argv; messages contain provider/path/status only; `key_check.json` carries no secret; the new warning text carries no secret; test secrets are fake. Grep for `sk-…`/Bearer/password literals in the changed program files found nothing. The manifest byte values for the five program files match the supplied numbers (`nova-setup.js` 286461 at `:3847`, `vibe_keys.py` 42629 at `:4062`, `vibe_opencode.py` 16871 at `:4082`, `vibe_runner.py` 170335 at `:4127`, `vibe_setup_opencode.py` 63359 at `:4167`), and the `files` section has 141 entries, matching the supplied "141 manifest files".

## Verified clean

- Round-1 High 1 and High 2 fixed at the real call sites, with red/green-shaped tests that fail on the old contract (stale-cache state source, server-call recorder).
- `keep_store` guards *every* deletion path in `sync_reset` (CLI store logout, server reset); `_reset_server_credentials` has a single call site.
- `test_request` uses the same gated provider set as the panel (`_access_view`) without becoming stricter; guard precedence consent → model → connection is preserved.
- Auth-list-only connection (`_connected_providers`, `vibe_setup_opencode.py:833-835`), OAuth flag derived only from `method == "oauth"` (`:429-476`).
- `check_key` still never resets (no `sync_reset` reference in `vibe_setup_opencode.py`).
- i18n: `not_connected` is mapped and translated DE/EN.
- `remove_entry` warning contract pinned by tests on both sides.
- Browser fixes A–C are production-side behaviour, not test appeasement; the fixture change is isolation only.
- Test counts in the docs reconcile where checkable: `test_keys.py` has exactly 59 test methods, `test_setup_opencode.py` 112 + `test_setup_opencode_api.py` 20 = 132, and `ModelsRefreshAfterSyncTest`/`OAuthProvidersTest` have 8/6 cases as documented.

## Could not verify

- **No shell:** no `git diff`/`git status`, no test runs, no `verify.sh`, no `ruff`, no SHA-256 or file-size recomputation. Byte counts and hashes are taken from the supplied evidence; the manifest values match the supplied numbers, but I did not recompute them.
- **Red→green claims** for each fix (including the browser fixture reproduction) are supplied evidence only; I read the tests and judged them substantive but did not run them.
- **Browser counts:** the reported `Ran 54` for `tests/browser/test_setup_ui` does not obviously reconcile with the 40 test methods in the current file (the base class `SetupUIBase` has 7 tests inherited by 7 subclasses, which could change the count in either direction); I could not run the suite to settle it.
- **Baseline-identical browser failures:** I did not reproduce the targeted baseline run.
- **Real OpenCode 2.6.7:** actual `auth import`/`auth list` behaviour, whether a running server sees CLI imports, and the sandbox DB interaction remain unverified here.
- **Final gate ordering:** that the last `verify.sh quick` ran after the last edits is supplied evidence.

Verdict: PASS
