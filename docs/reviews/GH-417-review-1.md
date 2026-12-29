## Review Report — GH-417

**Summary**
The change set (9 modified files + 1 new feature doc, all uncommitted against `28e6d81e9cafa95945115c8827838c0915ed7ccc`) fully addresses the ticket: optional project-guide steps are labelled `(optional)` in both the Description tab headings and the step overview, the progress line reports required and optional counts derived dynamically from `step.required === false`, and a bilingual note explains that *Mit Agent entwerfen* requires a configured OpenCode model. Existing behavior (progress counting, in-place progress update after save, chat draft, setup guide, i18n) is preserved, tests are additive and exercise real rendered behavior, and documentation/manifest are consistent.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor/Optional 2 (non-blocking suggestions).

### Acceptance Criteria and Evidence

| Criterion | Status | Implementation / Verification Evidence |
|---|---|---|
| Optional steps clearly marked in section headings and step overview | PASS | `bin/web/nova-project-status.js:125-133` (`nvpGuideTitle` appends existing `{{title}} (optional)` when `step.required === false`); `:205-226` adds `data-nv-guide-step-optional` and `(optional)` label to both `section[data-nv-guide-step-id]` and `nav button[data-nv-guide-step]`. `tests/browser/test_project_ui.py:3431-3581` checks all 8 sections/buttons in EN and DE, exact optional IDs `entscheidungen`/`offene_fragen`, exact DE/EN headings (`7. Festgelegte Entscheidungen (optional)`, `8. Offene Fragen (optional)`), and no suffix on required steps. |
| Count matches number of sections / explains 6 vs 8 | PASS | `bin/web/nova-project-status.js:176-190`: `requiredSteps = steps.filter(s => s.required !== false)` (6), `optionalSteps = steps.filter(s => s.required === false)` (2); `progressText` adds `· {{optional}} optional` only when optional steps exist → `0/6 Pflichtschritte · 2 optional` (EN `0/6 required steps · 2 optional`), with sections numbered 1–8. Verified by `tests/browser/test_project_ui.py:3475-3485, 3599-3606` and preserved by existing progress regex checks at `:3396-3400, 3694-3711`. |
| Counting logic bound to `step.required === false`, not hardcoded IDs | PASS | `bin/web/nova-project-status.js:129, 176-177, 208, 225` uses the boolean criterion everywhere; fallback `required !== false` keeps prior semantics for steps without the flag. Backend contract: `src/vibe/vibe_guide.py:53-118` (6 `True`, 2 `False`). |
| Existing behavior preserved (progress on save, chat draft, setup guide) | PASS | `bin/web/nova-project-status.js:245-259` still updates `statusById` and calls `setTx(progress, progressText(filledCount()))` without re-render; `:137-165, 227-234` chat-draft path unchanged apart from prompt title; `bin/web/nova-setup.js` untouched (already marks optional fields at `:4175-4205` and explains guide optionality at `:4231-4236`), confirmed by extended assertions in `tests/browser/test_setup_on4_ui.py:1146-1184` across DE/EN. |
| Short model hint for *Mit Agent entwerfen* in DE/EN | PASS | `bin/web/nova-project-status.js:197-198` renders one `p[data-nv-guide-agent-hint]` when steps exist; `:866-867, 881-882` register EN `Draft with agent requires a configured model in OpenCode.` and DE `Mit Agent entwerfen benötigt ein eingerichtetes Modell in OpenCode.`. Verified for visibility, count, wording, and no language leakage in `tests/browser/test_project_ui.py:3486-3504, 3607-3627`. |
| i18n correctness, no English fallback, reuse of `{{title}} (optional)` | PASS | New progress and hint keys are registered in both `en` and `de` in the same `VIBE_I18N.extend` block (`bin/web/nova-project-status.js:860-892`). `{{title}} (optional)` exists in both languages in `bin/web/nova-setup.js:5387, 5819`, loaded via `bin/web/index.html:83, 90` before render. `tests/unit/test_ui_language_consistency.py:1919-1966` validates assistant and setup titles in both languages; static coverage verified by supplied `test_i18n_coverage` run (101 tests OK, 2 skipped). |
| Test quality (real behavior, no weakened checks) | PASS | `git diff` on all three test files contains additions only, no removed assertions. New tests verify DOM attributes, visible text, visibility, language switching, exact step IDs/markers, and `assert_clean_page` / `assert_no_page_errors`. Browser helper JS builds a `label[for="..."]` selector from field IDs (backend-defined in test fixture), no untrusted input, no `innerHTML`/eval. |
| Documentation and import manifest | PASS | `docs/features/GH-417.md:1-67` (English, proportional, accurate links/verification table), `docs/features/README.md:243` link, living docs `docs/features/current/projects.md:109-115` and `docs/features/current/ui-shell.md:36-42`, German `docs/handbuch.md:199, 262`, `docs/import-manifest.json:2-18` (GH-417 entry listing all 10 files) and updated size/SHA-256 at `:3860-3864`. Supplied `check-import-manifest.py` reports 141 files matching. |

### Findings

**Required fixes:** none.

**Optional suggestions (Minor, non-blocking):**
1. `bin/web/nova-project-status.js:142-146` — `nvpGuideChatPrompt()` now uses `nvpGuideTitle(step)`, so agent-draft prompts for optional steps include `(optional)` in the section title (e.g. `Draft the “Locked decisions (optional)” section …`). Harmless and arguably informative, but if prompt titles should stay plain, resolve the raw title without the optional suffix there.
2. `docs/features/GH-417.md:13` — "failed silently without a configured model" is slightly imprecise: `vibe_guide.start_agent()` (`src/vibe/vibe_guide.py:642-701`) starts a tmux run whose failure appears in the log/toast rather than being literally silent. "gave no upfront explanation of the model requirement" would be more exact.

### Verification Limits
- Review was read-only; no tests or scripts were executed by me. All check results cited above are the tester-supplied results on the final state (DescriptionTest 6 OK; setup guide field test 1 OK; 101 unit tests OK/2 skipped; `scripts/verify.sh quick` exit 0 with 141 manifest files, 257 syntax checks, no secrets).
- The full browser suite was not supplied; static inspection of other tests referencing `[data-nv-guide-step]` (`tests/browser/test_guides_ui.py`, `tests/browser/test_setup_completion_ui.py`) shows they target unrelated setup-provider cards or only assert presence/prefixes, so no expected regression.

Verdict: PASS
