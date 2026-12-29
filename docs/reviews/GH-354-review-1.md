# Review Report — GH-354 (Round 1)

**Change set reviewed:** uncommitted worktree state at branch `feature/korbat/gh-354` vs start commit `82cf6f9` — `bin/web/nova-agents.js`, `tests/browser/test_agents_ui.py`, `tests/unit/test_agent_management.py`, `docs/features/current/agents-models.md`, `docs/features/README.md`, `docs/import-manifest.json`, plus new untracked `docs/features/GH-354.md`. Verified via `git status`/`git diff` and direct file reads. No `src/vibe` file is touched; the change set matches the handoff exactly.

## Satisfied criteria (shared evidence)

- **Role field in each agent's settings (ticket requirement):** `nvAgentEditor` now renders `select[data-nv-field="role"]` with `aria-label`, blank option `— keine Rolle —`, and options from `NV_AGENT_ROLES` (`nova-agents.js:841-848, 1229`), the same 7-role catalog as the wizard (`nova-agents.js:28-29`, wizard at :566). Prefill comes from the `/api/agents` list row (`agentRow.role`, `nova-agents.js:831-841`); `agents_all()` supplies `role` for global agents and `""` for project agents (`vibe_agents.py:649`), so prefill works without backend changes.
- **Persistence, reload, list/card update:** save sends `payload.role` only when changed against `roleBaseline`; empty string explicitly clears; `roleBaseline` is refreshed only after a successful save (`nova-agents.js:915, 1033-1037, 1044-1048`). Browser test `test_editor_role_selection_persists_and_updates_list_card` verifies `profiles.json`, reload prefill, and the card `data-nv-role` pill; `test_editor_role_can_be_cleared_to_no_role` verifies clearing end-to-end.
- **Unrelated/raw-text saves preserve role:** raw-mode save never includes `role`; structured save diffs only `structuredValues()` (explicit field list at :907-912, so the role select cannot leak into `values`/`agent_render_fields`). Browser test `test_save_unrelated_field_and_raw_text_keep_the_existing_role` asserts `role` absent from both payloads and `profiles.json` unchanged.
- **Project-agent guard:** control visible but disabled with the system-wide-only hint for `scope !== 'global'` (:845-848); `role` never sent (:1035). Browser test `test_project_agent_role_control_is_disabled_and_not_sent` verifies disabled state, hint text, and payload. Matches the pre-existing backend rule (`vibe_web.py:4120-4121`) and the GH-321 subagent-permission pattern.
- **Backend validation with visible error, no file/role change:** the existing `POST /api/agent` save path rejects unknown roles and last-vibe demotion before writing (`vibe_web.py:4114-4135`); errors surface in the editor's form error box (:1040). New unit tests (`test_api_save_rejects_an_unknown_role_without_changing_roles`, `test_api_save_rejects_demoting_the_last_vibe_agent`) make real HTTP calls against a spawned server and assert 400, unchanged agent file, and unchanged `profiles.json`. Browser test `test_editor_rejects_demoting_the_last_vibe_agent` asserts the visible form error plus unchanged file and role.
- **i18n:** new hint string registered for en and de via `VIBE_I18N.extend` (:1269, :1284); reused keys `Rolle` / `— keine Rolle —` confirmed present in `i18n-en-1.js:366,368` and `i18n-de-1.js:367,369`.
- **Test quality:** 6 new browser cases exercise observable behavior (DOM, captured request bodies, on-disk `profiles.json`/agent file, reload, list card, form error) with meaningful failure messages; only additions, no existing assertions weakened. The reported red-before-fix (6 browser tests failing on the missing select) and green results are supplied tester evidence, plausible given the assertions target the previously absent selector.

## Supplied evidence (not re-run by me, per read-only role)

- Focused browser runs (6 new cases OK; full `EditorTest` 18 OK), unit modules (test_agent_management 204 OK; manifest/docs 24 OK), `verify.sh quick`/`package` exit 0, and `verify.sh full` exit 7 with 9 pre-existing failing modules. The 9-module failure set matches exactly the pre-existing set documented in `docs/features/GH-456.md:92-98`, and `ToastLanguageTest.setUpClass` is recorded in `docs/known-issues.md:421`. Consistent and credible; no baseline entry was changed.

## Findings

**Blocking:** none.

**Minor / optional suggestions (non-blocking):**

1. **Suggestion — catalog duplication has no sync test:** `NV_AGENT_ROLES` (`nova-agents.js:28`) is a frontend copy of backend `ROLE_NAMES`. Drift would currently surface only via the browser catalog test on the frontend side. If the catalog ever grows, consider asserting backend/frontend set equality in one place. Not required now; the backend catalog is pinned by an exact-set unit test.
2. **Suggestion — no unit test for project-scope `role` rejection on the API path:** the `scope != "global"` guard (`vibe_web.py:4120`) is pre-existing, untouched code, and the frontend never sends `role` for project agents (browser-tested). A one-line API test would pin the backend guard independently; optional.

Documentation is consistent: English living doc in `agents-models.md`, English delivery record, README index entry, and manifest entry with refreshed bytes/SHA-256 for `nova-agents.js` (hash verification covered by the supplied quick check, manifest 142 files match).

Verdict: PASS
