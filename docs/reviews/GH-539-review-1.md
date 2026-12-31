# GH-539 Independent Review — Round 1

## Context / Scope

- **Change set reviewed:** `git diff f4403b2` (11 modified files: `src/vibe/vibe_mcp.py`, `src/vibe/vibe_web.py`, `bin/web/nova-settings-mcp.js`, three test files, five docs/manifest files) plus untracked `docs/features/GH-539.md`. `git status --short` showed exactly these 12 paths; no other modified or untracked files.
- **Rules / specs read:** `TICKET-GH-539.json`, `SPEC.md` (MCP management §§127–135, MCP connection checks §§137–144), root `AGENTS.md`, `docs/features/current/mcp.md`, and surrounding implementations (`vibe_mcp.entry_enabled`/`test`/`list_all`, `vibe_web` envelope dispatch and `_error`, `F34SettingsBrowserTest` harness, `scripts/check-import-manifest.py`, `scripts/verify_engine.py`, `.vibe/project.env`).
- **My own checks (read-only):** full diff and `git diff --numstat` (tests: 110/0, 37/0, 107/0 added/deleted — no test weakened or removed), byte-delta cross-check of the three manifest-updated program files against `git diff --stat`, and confirmation that `VERIFY_QUICK` includes `check-import-manifest.py` (size + SHA-256 verification of all scoped files).
- **Supplied evidence (not executed by me):** red runs (2 unit fails on toggle negation, 1 web-API fail missing `enabled`, browser fail `Der Umschaltzustand ist nicht über GET /api/mcp persistiert: True`), focused green runs (65 unit tests OK; `McpLayoutTest` OK), `verify.sh quick` Exit 0, `verify.sh package` Exit 0, `verify.sh full` Exit 0 (`4774 Tests, 126/126 Module bestanden, 0 fehlgeschlagen`, `VERIFY_RESULT: mode=full tests=4774 failed_modules=0`). Because `quick` runs `check-import-manifest.py` and exited 0, the updated sizes/SHA-256 in `docs/import-manifest.json` are covered by supplied output; I did not recompute hashes myself.
- **Evidence gaps:** no independent test/gate execution (shell limited to git commands); `docs/reviews/GH-539-review-1.md`, listed in the manifest work-package entry, is this report and is not yet present in the worktree.

## Acceptance criteria

| Criterion | Implementation evidence | Verification evidence |
|---|---|---|
| Toggle without `enabled` negates stored state in the config file, both directions | `src/vibe/vibe_mcp.py:647` — `(not entry_enabled(e)) if enabled is None else bool(enabled)`; both `enabled`/`disabled` written at `:648-649`; explicit `enabled` and CLI `on`/`off` (`:1555`) unchanged | `tests/unit/test_mcp_config.py:461-496` — real file reads in `servers` and `classic` layouts, both directions, both keys asserted; supplied red run showed `True is not False` / `False is not True`, now green |
| API returns resulting state; UI adopts it or reloads GET, no local flip | `src/vibe/vibe_web.py:4755-4758` — `extra["enabled"] = bool(en)` in top-level envelope (`vibe_web.py:2161-2167`), message unchanged, error paths leave `extra` empty; `bin/web/nova-settings-mcp.js:234-251` — `ok:false` aborts, `answer.enabled` boolean adopted, otherwise reloads `GET /api/mcp`, sets `server.enabled`, updates badge/button in place, no `NV.render` | `tests/unit/test_opencode_adapter.py:806-840` — real dashboard process + real temp `opencode.json`; asserts `enabled` bool in response, in file, and in `GET /api/mcp`, both directions; supplied red run showed response `{'ok': True, 'message': 'aktiviert'}` without `enabled` |
| Card, GET /api/mcp and file agree after click and after reload | JS in-place update plus full reload sourcing `GET /api/mcp` (`nova-settings-mcp.js:18-23, 226-228`) | `tests/browser/test_settings_ui.py:4034-4074, 4096-4156` — real backend (no mocked toggle response, `F34SettingsBrowserTest:2927-3016`), two toggles, two `page.reload()` cycles, file and `GET /api/mcp` assertions, `nv_render_count()` unchanged; supplied browser red run → green |
| Connection test against backend-disabled server starts no connection and reports deactivation; active server unchanged | `src/vibe/vibe_mcp.py:1427-1433` refuses disabled persisted entry with `ValueError` before process start; `_post_mcp` `test` branch unchanged (`:4759-4761`); JS displays `report.error`/`answer.message` (`nova-settings-mcp.js:274-281`) | `tests/unit/test_opencode_adapter.py:842-872` — `ok:false`, deactivation regex, and marker file absent (no process start); `tests/browser/test_settings_ui.py:4078-4089` — disabled-card test shows deactivation text; active-server test covered by unchanged `test_mcp_test.py` in supplied green full run |
| Unit/integration tests use real config file, both directions; browser test unmocked | Real isolated `HOME`/`VIBE`, real `opencode.json` and real dashboard subprocess in `WebMcpSaveApiTest.setUpClass` (`:664-715`) and `F34SettingsBrowserTest.setUpClass` (`:2930-3016`); test additions only, zero deletions | Supplied red/green runs and full run green confirm the assertions fail for the intended reason before the fix |
| Existing MCP functions unchanged | Diff production code is 1 line in `vibe_mcp.toggle`, 1 line in `_post_mcp` toggle, and the JS toggle handler; `save`, `delete`, `get_entry`, masking, backup/restore and `test` untouched | `tests/unit/test_mcp_config.py` masking/backup/delete/save cases intact (`:158, 498-519, 692, 762-891`), `WebMcpSaveApiTest.test_save_success_message_has_no_version_hint` retained; supplied full run 0 failures |

Documentation and manifest: `docs/features/current/mcp.md:51-55`, `docs/handbuch.md:593-597`, `docs/features/README.md:116`, `docs/features/GH-539.md`, and `docs/import-manifest.json:4877-4895` (work-package entry) plus refreshed sizes/hashes for the three program files are consistent with the diff and with prior entry conventions (e.g. GH-530 at `:4839-4876`). `docs/known-issues.md:330-353` correctly narrows the pre-existing settings-browser failures from three cases to the two unrelated ones (`McpTest` Playwright/greenlet hang, `ParityTest` `priority` timeout) and records that `McpLayoutTest` is now green. No secrets or test/gate weakening in the diff.

## Findings

### Blocker
None. All six acceptance criteria are supported by implementation and supplied verification evidence.

### Major
None.

### Minor
None.

### Nit (optional suggestions)
1. `bin/web/nova-settings-mcp.js:241-250` — fallback branch: if `GET /api/mcp` succeeds but contains no matching scope/name entry, `active` keeps its previous value while the success toast is still shown. With the current backend `answer.enabled` is always a boolean, so this path is effectively dormant; if hardened, show an error instead of implicitly retaining the old state.
2. `docs/features/current/mcp.md:3` — the "current as of 2026-12-06" status date was not refreshed although the toggle contract was added on 2026-12-31; updating the date would keep the living doc precise.
3. `tests/browser/test_settings_ui.py:4109-4126` — the badge text is asserted twice for the second toggle (once inside `wait_until`, once via `assertIn`); harmless redundancy.

Verdict: PASS
