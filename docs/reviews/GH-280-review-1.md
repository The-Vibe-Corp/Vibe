## Round-1 Review — GH-280 "Agent Chat gh-278"

### Summary
The complete supplied change set was inspected against the baseline snapshot of start commit `e0007da` (production code, both test modules, manifest, and all documentation changes). All three ticket criteria are implemented and supported by behavior-level tests. No Critical/High/Medium (blocker/major) defect was found.

Finding counts: **0 blockers, 0 majors, 4 minor suggestions.**

### Acceptance criteria

| # | Criterion | Status | Implementation evidence | Verification evidence |
|---|---|---|---|---|
| 1 | Vibe chat and agent-assisted flows always use the global Vibe agent (reserved role `vibe`), never project `AGENT` | **PASS** | `src/vibe/vibe_guide.py:489-506` replaces `_project_agent()` with `_vibe_agent()` calling `vibe_agents.vibe_agent_name()`; `:650` `agent = agent or _vibe_agent()`; `:738` `agent_status()` uses the same resolver; `:625-639` passes the resolved name explicitly via `--agent`; `:674` adds `unset AGENT` after sourcing `project.env`. Web caller `src/vibe/vibe_web.py:3271-3278` passes no `agent`, so no user/project-controlled path exists. Chat/verify flows already used the global resolver (`vibe_chat.py:542`, `vibe_verify_ai.py:142`). | `tests/unit/test_project_guide.py:424-450` (global agent wins over `AGENT=project-agent`), `:452-480` (empty global role → no run, no project fallback), `:514-531` (`agent_status` global/no agent). `GuideApiFixture:809-828` configures a **real** global role/agent in isolated state and HOME while leaving `AGENT=test-agent`, so the API path is not mocked out. Supplied: `test_project_guide` 43 tests OK. |
| 2 | Wrong error message must point at the global Vibe role | **PASS** | `src/vibe/vibe_guide.py:498-501`: `Kein Vibe-Agent konfiguriert: Ordne einem globalen Agenten die Rolle 'vibe' zu, …`. The old string exists only in a historical review doc (`docs/reviews/V-010-review-1.md:18`), not in production code. | `tests/unit/test_project_guide.py:452-512` asserts no `project.env`/`AGENT in` in the message and that it names the global role; also asserts no agent run was started. |
| 3 | "KI-Vorschlag" chat visible/clickable over the verification edit view | **PASS** | `bin/web/nova.css:2422`: `.nv-chat` `z-index: 58 → 70`; edit view/scrim are 66/67 (`:2006-2009`), context panel 68/69 (`:2004-2005`); skip link 100 and enlarged output 90 stay above the chat. UI path `nova-project-verify.js:218-231` → `nova-chat.js:1000` (`chatOpen(true)`). | `tests/browser/test_verify_scripts_ui.py:105-171` sets a real global role, opens Settings → Verification → Edit, clicks KI-Vorschlag, asserts chat state `open`, panel visible, edit view still visible, and uses `document.elementFromPoint` to prove the panel centre and input are hit by the chat, not the edit view/scrim. Supplied: 3 tests OK; `test_chat_ui` 8 tests OK. |

Documentation and evidence: `docs/features/GH-280.md` is a concise English delivery record; `docs/features/current/support-chat.md:79-88` documents global-only assist flows and the overlay behavior; `docs/trilium-index.md:102` records note `rPjCL7oteZNR`, which I read directly and confirmed exists, is in German, and describes scope plus the KI-Vorschlag how-to. `docs/import-manifest.json:3-11` adds the GH-280 entry and `:2857-2859`/`:2972-2974` refresh both program-file hashes (baseline had `d7ac…`/100762 and `f4df…`/27595). Supplied `verify.sh full` result: 3524 tests, BASELINE-OK, exit 0; `quick` OK.

### Required fixes
None.

### Optional suggestions (non-blocking)
1. **Minor — test gap:** `tests/unit/test_project_guide.py:401-422` checks the argv but never asserts `unset AGENT` at `:674`. A one-line `assertIn("unset AGENT", argv)` would lock in the environment-leak defense.
2. **Minor — residual design risk:** `src/vibe/vibe_guide.py:643,650` keeps an `agent=` override. No production caller supplies it, but a future caller could bypass the global-only rule. Consider restricting it to `vibe_agent_name()` or removing it; the current docs at `docs/features/GH-280.md:14-15` already disclose it.
3. **Minor — docs hygiene:** `docs/features/current/support-chat.md:99-102` "History" still lists only GH-278; add a GH-280 line for consistency with the delivery record.
4. **Minor — test isolation:** `tests/browser/test_verify_scripts_ui.py:116-118` writes `profiles.json` into the shared class-level `state_dir` without cleanup, which could affect later tests in that module that assume no `vibe` role. None currently do, so this is benign.

### Reviewed revision and verification limits
- Reviewed: working-tree change set vs. baseline of `e0007da` (tracked: `vibe_guide.py`, `nova.css`, `import-manifest.json`, `test_project_guide.py`; new: `test_verify_scripts_ui.py`, `GH-280.md`; documentation: `support-chat.md`, `trilium-index.md`). The Trilium note was verified via MCP.
- Limits: shell/Git execution was denied in this reviewer session, so I did **not** independently rerun the listed test/verify commands or recompute SHA-256 values; those results are supplied check output, distinguished from my own file inspection. Consequently I also could not run `git status` to rule out untracked files beyond the supplied change-set list; the listed files plus baseline comparison define the reviewed scope.

Verdict: PASS
