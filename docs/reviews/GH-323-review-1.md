# GH-323 Review (Round 1)

## Independent review — GH-323 "Zentraler Vibe Agents"

### Summary
The complete supplied change set was inspected against starting commit `0ddb0b8` (cross-checked against the sibling `-baseline` copy for the key files). All acceptance criteria are implemented and backed by tests, documentation, and a verified German Trilium page. No blocker, major, or required-minor findings. Three optional accessibility/test-coverage suggestions.

**Finding counts:** blocker 0 · major 0 · minor 3 (optional) · required fixes 0

### Acceptance criteria

| Criterion | Status | Location & evidence |
|---|---|---|
| Set/change central Vibe agent in Agents UI | PASS | `bin/web/nova-agents.js:239-306` (card), `:315`/`:520` (mounted in list), `:278-279` (POST role); backend `src/vibe/vibe_web.py:3573-3580`; browser `tests/browser/test_agents_ui.py:1792-1848` (set, switch, no reload) |
| Effect across Vibe immediately, no restart | PASS | `vibe_web.py:2070-2073` uncached status; `vibe_services.py:648`; `tests/unit/test_web_routes.py:1689-1709` (same-process GET after state change); `tests/unit/test_agent_management.py:1825-1848`; browser marker proves no reload (`:1816-1842`) |
| Warning on every view, pointing to Agents UI | PASS | `bin/web/index.html:43-49` — static banner is a sibling of `<main>` (`:53`), so present on all views; `nova-core-shell.js:159-172`, `:219-232`, `:935`, `:939-944` (boot + 5 s poll); link navigates to `#/agents`; `nova.css:396` global `[hidden]{display:none!important}` correctly hides it; browser `:1743-1790` |
| Role uniqueness / error paths | PASS | Pre-existing `vibe_agents.py:382-428` enforces single `vibe` holder and last-holder protection; `test_agent_management.py:1850-1876`; POST failure contract `vibe_web.py:1825-1829`, `:1629-1634` is handled by `nova-agents.js:280-284` (`result.ok === false`) |
| Security / auth | PASS | New route is non-public (`vibe_web.py:1503`) and goes through token check (`:1774-1776`); token requirement asserted in `test_web_routes.py:1677-1679`; no secrets in changed files |
| i18n DE/EN | PASS | `nova-core-shell.js:106-117`; `nova-agents.js:1226-1255`; all new strings have EN/DE entries |
| Manifest, baseline, feature docs, Trilium | PASS | `docs/import-manifest.json:2962-2973` + file hashes at `:3027`, `:3038`, `:3057`, `:3162`, `:3442`; `docs/baseline.md:227`; `docs/features/GH-323.md`, `docs/features/current/{agents-models,ui-shell}.md`; Trilium note `QCKwbdsQct9I` read and confirmed German with scope and how-to |

### Verification evidence
Supplied by orchestrator (not independently re-run by the reviewer, since shell execution was denied for this reviewer): unit run 8 tests OK; Playwright run 4 tests OK with no page errors; `verify.sh quick` exit 0; `verify.sh full` → BASELINE-OK, 3958 tests, 4 pre-existing baseline-failed modules, GH-323 modules green. The reviewer verified source/test content and Trilium documentation directly.

### Optional suggestions (non-blocking)
1. **Minor / suggestion** — `bin/web/index.html:46` banner has no `role="status"`/`aria-live="polite"`, so its dynamic appearance is not announced to screen readers. The card's model hint (`nova-agents.js:264-266`) is not associated with the select via `aria-describedby`. Adding both would improve accessibility without changing behavior.
2. **Minor / suggestion** — `tests/browser/test_agents_ui.py:1743-1790` verifies the warning on Home and `#/agents` only. Since the ticket says *every* view, a short loop over the other nav views would directly prove that criterion (the static shell placement already guarantees it structurally).
3. **Minor / suggestion** — `nova-agents.js:278-279` card save updates the banner immediately; the older agent-editor role field (`:561-563`, saved via `action:'save'`) relies on the 5 s poll (`nova-core-shell.js:939-944`) for banner update. Returning `vibe_agent` on save too would make both UI paths equally instantaneous.

### Verification limits
Git/shell commands were permission-denied for this read-only reviewer, so the change set was taken from the orchestrator-supplied file list and spot-checked against the `-baseline` copy rather than produced from `git diff`; manifest hashes and test suites were not recomputed here. No files were modified.

Verdict: PASS
