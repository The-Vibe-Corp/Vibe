# Independent Review — GH-321 (Subagenten-Berechtigungen nicht einstellbar)

## Summary

The implementation of the per-agent subagent-permission control is correct and well covered. The wizard/editor behavior matches the contract in all inspected edge cases (raw mode, project scope, unchanged saves, empty custom, self-spawn preservation), and the server invariants were left intact as required. No Critical or High findings. One **Medium** finding concerns a required documentation artifact whose existence is claimed but could not be confirmed; one optional Minor suggestion.

Finding counts: Critical 0 / High 0 / Medium 1 / Minor 1.

## Acceptance criteria

| # | Criterion | Status | Location & verification evidence |
|---|---|---|---|
| 1 | Wizard step 3 `select[data-nv-field="task_mode"]` with none/all/custom, default none; custom shows eligible global checkboxes | PASS | `bin/web/nova-agents.js:75-133,545,650-655`; `tests/browser/test_agents_ui.py:2595-2644` asserts exact option values, default, i18n labels, hidden box, inclusion of tester/zweiter and exclusion of invalid-mode/project agents |
| 2 | Create sends exactly one form (`task_all: true` / `task_allowed` list / `[]`) | PASS | `nova-agents.js:617-628`; tests at `:2671-2701`, `:2703-2729`, `:2731-2756` capture POST `/api/agent` bodies and assert mutual exclusivity |
| 3 | Review page shows chosen subagent permission with name | PASS | `nova-agents.js:135-143,554-563`; test `:2647-2669` |
| 4 | Editor prefills `task_mode`/`allowed_agents` from the agent-list row | PASS | `nova-agents.js:778-786`; producer `src/vibe/vibe_agents.py:649-652`; test `:2962-2999` (v1-frontmatter fixtures parsed by existing server logic) |
| 5 | Editor sends fields only on change; unrelated and raw saves omit them | PASS | `nova-agents.js:929-949` (task logic inside structured-only branch; baseline refreshed after non-raw save); tests `:3001-3031`, `:3033-3090` |
| 6 | Project scope: control disabled, "nur systemweite Agenten" hint, fields never sent | PASS | `nova-agents.js:787-790,935`; test `:3156-3189` asserts `is_disabled()`, hint text, and POST body |
| 7 | Empty custom / none sends `task_allowed: []` | PASS | `nova-agents.js:626-627,937-939`; covered by tests in criteria 2 and 5 |
| 8 | Vibe self-spawn preservation and hierarchy invariants | PASS | UI filters own name for Vibe agent: `nova-agents.js:93-100,782-784`; server rules unchanged and verified present: `vibe_agents.py:483-538`, `vibe_web.py:3503-3538` (F32 rejection, project-scope rejection, cycle check) |
| 9 | i18n reuse, no i18n changes | PASS | All used keys exist at baseline (`i18n-en-1.js:431-434`, `i18n-en-2.js:80-82,458`, `i18n-de-2.js:13-16,136-138,516`); `git diff b7b4d03 --stat` shows no i18n file changed |
| 10 | Manifest entry + refreshed size/SHA-256 | PASS (structure) / NOT VERIFIED (values) | Entry added at `docs/import-manifest.json:2954-2961`; hash/byte fields updated at `:3022-3029`. Structure and JSON placement verified; independent recomputation of SHA-256 was not possible with the permitted read-only tool set (see limits) |
| 11 | Required Trilium scope page in German | NOT VERIFIED — see finding M1 | `docs/features/GH-321.md:79-80` claims it exists; Trilium MCP searches found no such note |

## Findings

### Required fix

**M1 — Required German Trilium documentation is absent while the delivery record claims it exists** (`docs/features/GH-321.md:79-80`).
The rule in `AGENTS.md` names Trilium an additional required documentation target and asks for a German page describing the realized scope. The delivery record states: `German scope page in Trilium: „GH-321 Subagenten-Rechte pro Agent in der Oberfläche“ (parent „Features“)`. Independent read-only Trilium searches returned no such note: full-text `GH-321` matched only three unrelated notes (GH-121 and two GH-324 notes), exact-phrase searches for the claimed title and `Subagenten-Rechte pro Agent` returned zero results, and `docs/trilium-index.md` has no GH-321 entry.
Consequence: a required documentation artifact is missing and the handoff evidence contains an untrue claim; a reviewer/handoff check cannot rely on the delivery record.
Recommended correction: create the German Trilium page under the "Features" parent describing the realized scope and how to use the new wizard/editor control (or, if the page is explicitly deferred to post-review closure, change the delivery-record wording to a future-tense status). This file is unchanged from `b7b4d03`, so the fix is documentation/process only — no code change needed.

### Optional suggestion (non-blocking)

**S1 — UI-specific Vibe filtering is not directly browser-tested.** The new self-exclusion logic (`nova-agents.js:93-100,782-784`) and the "custom with no checked agents" save path are not exercised by the 12 browser tests; server-side F32 is covered by existing unit tests (`test_agent_management.py:5858-5955`). Adding one editor case for a Vibe agent (own checkbox absent) would make the new UI behavior independently verifiable. No behavior defect observed; PASS is not blocked by this.

## Reviewed change set and verification limits

- Reviewed revision: worktree at `feature/m0p/gh-321`, comparing `git diff b7b4d03`. Actual change set is **four** files — `bin/web/nova-agents.js`, `tests/browser/test_agents_ui.py`, `docs/import-manifest.json`, and `docs/features/current/agents-models.md`. The task brief listed three; the fourth (living feature doc) was included in this review and is consistent with the implementation. No untracked files; no server-side files changed, as required.
- Checks were not executed by me (read-only reviewer, shell restricted to `git status`/`git diff`). Test-first red, focused green, adjacent suites, quick/package/full results, and manifest checksum value are supplied claims; I verified claims only where statically cheap (code, assertions, i18n keys, server invariants, manifest structure).
- SHA-256/byte values in the manifest could not be independently recomputed because hashing commands were not permitted in this session; only the entry and field updates were inspected.
- The test assertions are substantive (they inspect option values, payload bodies, checkbox states, and disabled state) and were not weakened relative to the contract.

Verdict: CHANGES REQUIRED
