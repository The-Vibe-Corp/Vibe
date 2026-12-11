# Review Report — GH-293 (ON-5 Klartext-Ergebnis je Arbeitspaket)

## Summary

The complete change set against starting commit `7843879` was inspected: 12 modified files (`bin/web/i18n.js`, `bin/web/nova-project-actions.js`, `bin/web/nova.css`, `docs/baseline.md`, `docs/handbuch.md`, `docs/import-manifest.json`, `scripts/setup-vibe.py`, `src/vibe/vibe_projects.py`, `src/vibe/vibe_services.py`, `src/vibe/vibe_web.py`, `tests/unit/test_i18n_coverage.py`, `tests/unit/test_setup_vibe.py`) and 4 new files (`docs/features/GH-293.md`, `src/vibe/vibe_results.py`, `tests/browser/test_results_ui.py`, `tests/unit/test_results.py`). The Trilium page "GH-293 ON-5 Klartext-Ergebnis je Arbeitspaket" (note `9vCcW6VJQjv1`) was read and confirmed present, in German, with a how-to section.

Finding counts: **Critical 0 / High 0 / Medium 1 / Minor 2 (suggestions)**.

## Acceptance criteria

| Criterion | Status | Location | Evidence |
|---|---|---|---|
| Every block shows "unbekannt" instead of empty when data are missing | **Partially met** (see Medium finding) | `bin/web/nova-project-actions.js` `drawStatus/drawChanges/drawCriteria/drawCost`; `src/vibe/vibe_results.py:230-267` | Browser test `tests/browser/test_results_ui.py:495-516` asserts `unbekannt`/`unknown` in all four blocks for a ticket without evidence; unit test `tests/unit/test_results.py:586-604` checks explicit empty/unknown values. The criteria block additionally emits a contradictory success claim (finding below). |
| A blocked ticket is never presented as completed | **Met** | `nova-project-actions.js:383-396,596-599`; `tests/unit/test_results.py:570-575` | `nvpResultStateText('blocked')` → "Blockiert – Umsetzung gestoppt"; outcome → "blockiert – nicht erledigt". Browser test `test_blocked_ticket_is_never_presented_as_done_in_de_and_en` (DE+EN) asserts absence of `erledigt|done|completed`. |
| Deterministic part usable without an agent | **Met** | `vibe_results.py:103-267,273-306`; `vibe_services.py:333-371`; `nova-project-actions.js:450-464` | All four blocks load from `GET /api/result` + `GET /api/costs` in parallel; agent starts only on explicit `result-draft` click. Browser test `test_card_exposes_four_stable_blocks...` opens the card without any agent run. |
| Agent draft isolation / apply-only / target language / no-invention / fail-closed sandbox | **Met** | `vibe_results.py:29-37,282-306,334-383,431-473,476-541` | Draft written to `.vibe/results/<ID>.draft.md`; only `draft_apply` moves it to `<ID>.md`. Prompt contains "Zielsprache"/"Target language", `UNBEKANNT` rule and "Erfinde keine Tatsachen"/"Do not invent facts". `_sandbox_command` mirrors F9 (`vibe_guide.py:594-622`) including `check()` fail-closed and post-`--ro-bind` `--bind` of the results folder. Unit tests cover all points (`test_prompt_names_the_target_language...`, `test_start_agent_fails_closed...`, `test_sandbox_wrapped_command...`). |
| i18n DE/EN, plural, placeholders, locale-dependent numbers/dates, currency with unit | **Met** | `bin/web/i18n.js` (marked GH-293 block); `nova-project-actions.js:326-369,404-419`; `tests/unit/test_i18n_coverage.py:251-331` | Marked block has identical key sets and identical `{{…}}` placeholders in DE/EN; singular/plural keys exist (`{{n}} Commit/Commits`, `{{n}} Datei/Dateien`). `nvpResultDate`/`nvpResultMoney` use `Intl.*` with `VIBE_I18N.locale()`. `costs_project` supplies `currency` and `unit: "1M"` (`vibe_costs.py:497-511`). `docs/handbuch.md` German section and English feature doc present. Supplied: DE/EN browser tests pass. Direct assertion that formatting actually *differs* by locale is absent (minor suggestion). |
| Security: token/host/origin/CSRF on write route; no path manipulation via ticket IDs; external links `_blank` + `rel`; no secrets in answers/logs | **Met** | `vibe_web.py:1584-1597,1694-1740`; `vibe_results.py:58-72,436-456`; `nova-project-actions.js:544-549` | `POST /api/result` is a normal `POST_ROUTES` entry → IP allowlist, `host_allowed`, `origin_allowed`/`Sec-Fetch-Site`, token check, `redact()` on messages. `_tid()` regex rejects separators/`..` and `_safe_path()` re-checks `realpath` containment. PR link is http(s)-only with `target="_blank" rel="noopener noreferrer"` (browser test asserts both). `log_request` strips query strings; messages pass through `redact`; `log_tail` mirrors the existing F9 pattern in `vibe_services.py:328`. Supplied: 403 token tests pass. |
| Quality: architecture, test coverage, documentation | **Met with suggestions** | `src/vibe/vibe_results.py`, `docs/features/GH-293.md`, `docs/handbuch.md`, Trilium page | Domain/service/thin-web layering follows SPEC architecture goals. Supplied test evidence: 33 unit result tests, 10 browser tests, 77 setup tests, `quick` exit 0, `full` exit 0 (8 known baseline failures). |

## Findings — required fix

### Medium — Evidence block claims success even when evidence is missing or criteria are unchecked

**Location:** `bin/web/nova-project-actions.js:596-605` (`drawCriteria`), with test data at `tests/browser/test_results_ui.py:43-49,81-85`.

**Evidence:** The outcome label is derived exclusively from the ticket state:
```js
var outcome = raw === 'done' ? tr('Nachweis vorhanden')
  : raw === 'blocked' ? tr('blockiert – nicht erledigt')
    : tr('offen');
var command = nvpResultText(data.test || record.test);
... tr('Nachweis: {{command}}', {command: command || tr('unbekannt')}), ' · ', outcome
```
It does not consider whether `test` is present or whether criteria are checked. The shipped browser fixture `AP-DONE` (state `done`) contains the unchecked criterion "Kosten nennen eine Einheit", yet the card still renders "Nachweis vorhanden". A `done` ticket with an empty `test` renders the self-contradictory line "Nachweis: unbekannt · Nachweis vorhanden". No test covers either case (`test_results.py:586-604` uses an `open` ticket).

**Consequence:** For the stated target audience (non-developers), the card asserts that evidence exists when the displayed evidence is explicitly unknown and when a criterion is visibly open. This contradicts the ticket's documented decision "Missing data is shown as **unbekannt**, never as an empty block or an implied success" (`docs/features/GH-293.md:80-81`) and the product goal of truthfully explaining a run without logs.

**Recommended correction:** Derive the outcome from evidence, not state alone: when `command` is empty/unknown or any criterion has `checked !== true`, render a translated status such as "nicht vollständig belegt" / "not fully evidenced" (or `unbekannt`/`offen`) instead of "Nachweis vorhanden"; keep "blockiert – nicht erledigt" for blocked tickets. Add a unit/browser case for `done` with missing `test` and for `done` with an unchecked criterion, and add the two new strings to the DE/EN block.

## Findings — optional suggestions (non-blocking)

1. **`bin/web/nova-project-actions.js` polling (`startPolling`, approx. 470-489):** A successful but empty GET response (`state.result = {}`) yields `running === false` and calls `stopPolling()`, so a draft that appears shortly afterwards would never be shown. HTTP errors are caught correctly; only an empty 200 triggers this. Consider preserving the last valid result and continuing to poll until the draft appears or the agent is definitively finished.

2. **`src/vibe/vibe_results.py` (`_sandbox_command`, `_log_path`, `start_agent`, `agent_status`)** largely duplicates the F9 helpers in `src/vibe/vibe_guide.py:586-654`. This follows the ticket's "nach dem F9-Muster" requirement and is acceptable, but extracting the shared sandbox/tmux helpers would reduce future drift (e.g., the F9-only `if vibe_sandbox is None` guard is absent here). Also, the `kind` parameter of `nvpResultCard` is unused.

## Reviewed revision and verification limits

- Reviewed change set: working tree of the package worktree diffed from `7843879`, including all untracked files listed by the orchestrator.
- Test results quoted above are **supplied evidence**, not re-executed by me, per instruction. I did not run `verify.sh`, unit suites, browser suites, or any agent/sandbox flow.
- I verified code structure, route wiring, i18n key placement, the German handbook section, the English feature doc, the import-manifest entries, and the German Trilium page by direct read-only inspection. I did not verify runtime hashes beyond the supplied `quick` result, and I did not observe a live agent draft run.
- Shell access was intermittently rejected by the environment; all relevant files were nevertheless read in full and the complete diff was obtained.

Verdict: CHANGES REQUIRED
