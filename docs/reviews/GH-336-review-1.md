## Review Report — GH-336 (unresponsive UI in OpenCode onboarding)

**Reviewed change set:** uncommitted work in `/var/log/custom/vibe/worktrees/vibe-GH-336-eed6ds0m` (branch `feature/korbat/gh-336`, base `2a9e18e`): `src/vibe/vibe_setup_opencode.py`, `bin/web/nova-setup.js`, `bin/web/nova.css`, `docs/baseline.md`, `docs/features/current/ui-shell.md`, `docs/import-manifest.json`, tests (`tests/unit/test_setup_opencode.py`, `test_setup_opencode_api.py`, `tests/browser/test_setup_ui.py`, `test_setup_on4_ui.py`), plus untracked `docs/features/GH-336.md` (read directly).

**Evidence caveat:** per my role I did not execute the test suites. All green/red run results cited below are *supplied* by the tester; my own verification is limited to reading the production code, tests, and documentation against the ticket criteria.

### Satisfied criteria

**1. Immediate response (complaint 1)** — `add_key`, `select_key`, `select_model` now return a slim `{ok, action, message, refresh: true, …extras}` (`_write_success`, `vibe_setup_opencode.py:897`) and no longer build the GET state on the write path; the client renders a busy line with the trigger disabled synchronously *before* the POST is sent (`nova-setup.js:2365–2370`). Browser test `test_busy_feedback_starts_before_the_saved_answer` proves via a 20 ms sampler timeline that the busy line appears before the success feedback, and `test_saving_a_key_reacts_immediately_and_loads_models_with_feedback` proves the loading line appears well before the delayed (2.5 s) model answer.

**2. Visible loading feedback while models are fetched (complaint 2)** — `opencodeModelsLoading` drives `data-nv-opencode-models-loading` (role="status") for the whole follow-up GET, suppresses *Keine Modelle gefunden.* during the refresh (`nova-setup.js:1938–1942`, verified by `test_no_models_message_is_suppressed_while_the_model_list_reloads` and the sampler offenders assertion), keeps save/model triggers disabled (verified across all samples in `test_save_and_model_choice_are_disabled_while_the_model_list_reloads`, which also proves the fresh list including `opencode/extra-test` is finally shown), and a skipped refresh is retried once (`openCodeRefreshAfterWrite`, `nova-setup.js:2344–2363`).

**3. Better guidance (complaint 3)** — `data-nv-opencode-model-help` names coder/reviewer role agents, the default team, and states the mandatory model choice for the Vibe-agent step; `data-nv-vibe-agent-model-help` states what to do next and why. Registered in both `VIBE_I18N.extend` dictionaries (en translated, de identity); the generic parity tests in `tests/unit/test_setup_i18n.py` (en↔de keys, non-empty values, placeholder match) plus browser test `test_model_choice_guidance_is_shown_in_de_and_en_at_390px` (both languages, both paragraphs, mandatory wording, no horizontal scrolling at 390 px) cover this.

**4. No behavioral regressions in validation, vault, secrets, or state machine A–F** — verified by reading the code:
- `select_model` computes `connected` via the extracted `_connected_providers` with exactly the same set as the GET path (GET's connected rows = `auth ∪ (vault_provider if available)`, identical to the helper), so `invalid_model` / `model_not_usable` / `write_failed` semantics are unchanged; at most one `models_state` read.
- `add_key`'s accepted provider set (harness id + catalog + `auth_list` + vault selection, with one model-list read only as fallback) equals the previous `access.providers ∪ access.catalog` set. The vault-availability check now uses `_vault_view().available`, which computes `bool(vault_key)` — the same value the old code checked directly. Vault name dedupe (`provider`, `provider-2`, …) now uses the same single vault read.
- `install`, `create_vault_key`, `test_auth`, `test_request` keep `_success` with full state; `openCodePost` still applies `answer.state` for them, and `GET /api/setup/opencode` and the state-letter logic are untouched (reads only refactored into `_read_auth`/`_read_models_state`/`_read_catalog` with identical error handling). Other setup steps are unaffected.
- Secret non-disclosure: `_vault_view` masks entries, `_write_success` carries no state; unit and API tests assert the secret appears in neither answer nor panel text.

**5. Contract and documentation coherent** — `docs/baseline.md` POST row updated with the slim contract and fallback rule; `docs/features/current/ui-shell.md` documents the write contract, feedback, and guidance; `docs/features/GH-336.md` matches the implementation (including Limitations for the residual model-list read and background `syncOnce()`); `docs/import-manifest.json` has a GH-336 entry (including the untracked doc) and refreshed size/SHA-256 for the three program files.

**6. Tests are genuine and not weakened** — no new test per ticket, but behavior-focused cases: unit tests use recorders to prove the write path does not touch `probe`, `install`, `harness_selection`, `selected_model`, and (for known providers) `models_state`, and assert `refresh: true` with no `state`; the removed `_payload(result)["state"]...` assertions were replaced with a fresh GET assertion plus `assertNotIn("state", result)` — strengthened, not weakened. The red-before-green runs (7 unit/API + 6 browser failures, then 6 more for the validation-round gaps) are supplied by the tester and are plausible for the asserted contracts.

### Findings

No Critical, High, or Medium findings. Optional suggestions:

1. **Suggestion (Minor)** — `openCodeRefreshAfterWrite` retry branch (`nova-setup.js:2352–2362`): no test forces an overlapping load (e.g., an auth/models delay spanning the initial GET and a POST); behavior is verified by inspection only. A focused browser case with a long initial GET delay would close this. Non-blocking; the disabled-triggers and fresh-list tests cover the visible consequences.
2. **Suggestion (Minor)** — `.nv-opencode-live` (`nova.css:3145–3152`) is an opaque sticky block (z-index 6) that overlays scrolled content beneath it. Known and accepted trade-off; a translucent/backdrop-filter background could soften it if users report it.
3. **Suggestion (Minor)** — `openCodePost` dropped the old defensive `else { await loadOpenCode(); }` for success answers that carry neither `state` nor `refresh`. With the current server contract this path is unreachable, but a future slim-action caller that forgets the `answer.refresh` check would silently keep stale state; a fallback `if (!answer.state && !answer.refresh) loadOpenCode()` would make the client robust.
4. **Suggestion (Minor)** — the live wrapper (`nova-setup.js:2285`) wraps `openCodeFeedbackNode()`'s own `.nv-opencode-feedback` div, producing nested flex containers of the same class; harmless, could be collapsed.

**Known notes re-judged:** the untested overlap-retry branch (suggestion 1), the sticky overlay (suggestion 2), and the residual single model-list read in `select_model`/`add_key` fallback (documented limitation, covered by the loading line) all remain non-blocking.

**Evidence status:** all required criteria are supported either by supplied test results consistent with what the code and tests actually assert, or by direct code inspection. Test execution itself was not independently re-run (role restriction); the supplied `verify.sh full` (exit 0, `VERIFY_RESULT: mode=full tests=4031 failed_modules=0`) and focused runs are treated as tester-supplied.

Verdict: PASS
