# Independent Review — GH-418 (round 1)

Scope: complete uncommitted working-tree diff against starting commit `28e6d81` (full unified diff at `/dev/shm/vibe-sandbox-1000/vibe-da7924dc85/tmp/opencode/gh418.diff`, 1944 lines), plus the untracked new file `docs/features/GH-418.md`. Ticket `TICKET-GH-418.json`, `AGENTS.md`, and `SPEC.md` were read.

## Summary

All seven bullets of the PO Finding 11 report are covered: the three items already delivered by GH-408 remain intact in code and tests, and GH-418 adds header text labels with DE/EN accessible names, distinct global/project settings names, context-specific save labels, modal `inert` background handling, gates-table value/default/precedence help, and English rendering of the two known German server messages in run-failure dialogs. i18n key registration, test assertions, documentation accuracy, and the import manifest entry/list are consistent. No Critical, High, or Medium defects were found; two non-blocking Minor suggestions are listed.

Finding counts: **Critical 0 · High 0 · Medium 0 · Minor 2 (suggestions)**

## Acceptance criteria (per ticket bullet)

| Bullet / criterion | Status | Implementation location | Verification evidence |
|---|---|---|---|
| 1. "Continue later" produces visible feedback (GH-408, existing) | PASS | `bin/web/nova-setup.js:1532-1550` (`pendingGuideAction`, immediate toast), `:1555-1563` (deferred execution and wait toast), EN/DE `:5372-5373`, `:5794-5795` | Existing `tests/browser/test_guides_ui.py:854-934` asserts toast + card collapse in DE/EN and non-loss during a running check; prior `docs/reviews/GH-408-review-1.md:17` records the green bundle. Unchanged by GH-418. |
| 2. Finish step lists exact missing prerequisites with jump controls (GH-408, existing) | PASS | `bin/web/nova-setup.js:4794-4824` (`renderFinishMissing`: step name, `nvSetupMessage(step)`, `data-nv-finish-open-step` → `selectStep`) | Existing `tests/browser/test_setup_ui.py:3334-3527` checks names, messages, jump targets, and absence of the list when complete; prior `docs/reviews/GH-408-review-1.md:19` records the green bundle. Unchanged by GH-418. |
| 3. "Arbeit starten" failure shows a persistent dialog with direct agent-management link, no German text in EN UI | PASS | GH-408 dialog/link: `bin/web/nova-project-core.js:493-522`; GH-418 English translations: `bin/web/nova-core-base.js:151-179` (`NEWS_PHRASES` entries for `'Sandbox nicht startbar'` and the missing-Vibe-agent sentence) and `bin/web/nova-project-core.js:450, :494` (`bt()` on both dialogs). Dialog titles already localized in `bin/web/nova-project.js:664, :667` | New `tests/browser/test_project_ui.py:1053-1137` (`test_missing_vibe_agent_dialog_is_english_in_english_ui`) and `:1139-1211` (`test_sandbox_not_startable_dialog_prefix_is_english_in_english_ui`) assert absence of the German phrases, presence of the English prefix/sentence, and the English action buttons; existing `test_missing_vibe_agent_dialog_links_to_agent_management` and `test_sandbox_not_startable_dialog_disables_sandbox_for_this_project` cover navigation/action. Docs: `docs/features/current/runs-output.md:56-63`, `security-sandbox.md:125-133`, `docs/handbuch.md:192, :215`. |
| 4. Overlaid edit view has unambiguous save labels and makes the background non-operable | PASS | `bin/web/nova-widgets.js:672-676` (`modal: true` on edit view), `:738-753` (`NV.confirmView` → `modal: true`); `bin/web/nova-core-shell.js:787-927` (`applyInert`, per-open `modal` flag, recalculation on open/close); context labels in `nova-project-verify.js:146-148`, `nova-project-status.js:491`, `nova-project-actions.js:1097`, `nova-project-detail.js:144`, `nova-settings-base.js:512, :745, :823, :967-970`, `nova-settings-mcp.js:172`, `nova-settings-teams.js:437`, `nova-setup.js:2196`. No generic `tr('Speichern')` button labels remain in `nova-*.js` (only dictionary compatibility entries). | New `tests/browser/test_verify_scripts_ui.py:183-334` asserts exact "Save check command"/"Prüfbefehl speichern" vs "Save session limit"/"Session-Grenze speichern" in DE/EN and that `main`, `header`, and the behind button are inert and unfocusable while the editor is open, then restored on close; `tests/browser/test_shell_ui.py:1300-1365` asserts the same for `NV.confirmView`; exact-label assertions added to existing cases in `test_project_ui.py:3246-3255, :3817-3826, :6512-6520`, `test_settings_ui.py:2723-2735, :3475-3485, :5238-5255, :5468-5480`, `test_setup_ui.py:2824-2837`, `test_teams_ui.py:868-882`. |
| 5. Distinct "Globale Einstellungen" and "Projekt-Einstellungen" | PASS | `bin/web/nova-core-shell.js:47, :57-75` (`NAV_KEYS.settings`, EN/DE extend); `bin/web/nova-project.js:206, :728-735, :841-848` | New `tests/browser/test_project_ui.py:1249-1270` asserts both labels differ and neither equals generic "Settings"/"Einstellungen" in DE and EN; `tests/browser/test_shell_ui.py:35-48` updated. Docs: `docs/features/current/ui-shell.md:10-25`, `projects.md:107-112`, `docs/handbuch.md:68-75, :270`. |
| 6. Gates table explains valid values, default origin, and precedence | PASS | `bin/web/nova-settings-base.js:64-75` (`nvGateHelpParts`: `Ganze Zahl ab 1. Standard: {{default}}` / `override` `ask`/`off` using `entry.default`), `:994-1000`, `:1069-1071` (precedence hint), `:967-970` ("Schranken speichern"); `bin/web/nova-settings-mcp.js:425-435, :475-484` (EN translations incl. bare `NV_SETTINGS_GATE_HELP` descriptions). Matches `src/vibe/vibe_gates.py:49-59, :107-127` validation and `src/vibe/vibe_web.py:1238-1259` `/api/gates` `default` field. | New `tests/browser/test_settings_ui.py:936-1042` reads `GET /api/gates` defaults and asserts numeric range + exact default for all four numeric gates, `ask`/`off` + default `ask` for `override`, precedence/origin/fallback words in the hint, and "Schranken speichern"/"Save gates", in both DE and EN. Docs: `docs/features/current/security-sandbox.md:32-38`, `ui-shell.md:312-320`, `docs/handbuch.md:400-405`. |
| 7. Header symbols get visible labels with DE/EN and accessible names | PASS (see Minor 1) | `bin/web/index.html:29-35` (`span.nv-action-glyph` with `aria-hidden="true"` + `span.nv-action-label`); `bin/web/nova-core-shell.js:50-76, :188-299` (`setTx` labels; `aria-label`/`title` include visible label: `Theme wechseln`/`Toggle theme`, `Meldungen anzeigen`/`Show notifications`, `Einrichtung`/`Setup` via `nova-setup.js:5036`, `Animationen: an`/`Animations: on` via `setAnimLabel`); `bin/web/nova.css:485-516` | New `tests/browser/test_shell_ui.py:579-697`: `HeaderLabelsTest.test_desktop_header_controls_have_visible_text_labels` checks all six controls' visible text and accessible names in DE/EN at the 1400px fixture viewport; `test_header_controls_keep_accessible_name_on_mobile_width` checks accessible names at 390px. Docs: `docs/features/current/ui-shell.md:22-34`, `docs/handbuch.md:75-78`. |

## Findings

### Required fixes
None.

### Optional suggestions (non-blocking)

**Minor 1 — Visible header labels disappear below 1400 px (`bin/web/nova.css:514-516`)**
- **Evidence:** `@media (max-width: 1399px) { .nv-top-actions .nv-action-label { display: none; } }` hides all new text labels ("Einrichtung"/"Setup", "Theme", "Animation"/"Animations", "Meldungen"/"Notifications", "Keine Sandbox"/"No sandbox") on common 1280–1366 px desktop widths, leaving glyph + tooltip/aria-label there. The 1400 px desktop test passes, and accessible names remain unambiguous at all widths, so the implementation matches its documented design.
- **Consequence:** The PO's original complaint (glyphs recognizable only via tooltip) can still occur on narrower desktop screens.
- **Recommended correction:** If broader desktop visibility is desired, lower the breakpoint (e.g. to ~1200 px) or use shorter labels/tighter padding so text fits without wrapping, and extend `HeaderLabelsTest` to the chosen width.

**Minor 2 — Inertness exemption includes every open panel and scrim (`bin/web/nova-core-shell.js:826-830`)**
- **Evidence:** `applyInert()` exempts `entry.panel` and `entry.scrim` for all `openEntries()`, not only modal ones or the topmost panel. While a modal confirmation or edit view is open, a previously opened non-modal context panel and its scrim remain clickable in the background.
- **Consequence:** Low risk; the behavior is intentional so a confirmation over the edit view keeps both panels usable and is documented in `docs/features/GH-418.md:115-121`, but it is slightly broader than strictly required for a modal.
- **Recommended correction:** If stricter modal semantics are ever needed, exempt only modal entries plus the topmost open panel, and add a nested-modal browser test.

## Checks

**Supplied check output (not rerun by this read-only review):**
- `bash scripts/verify.sh quick` — Exit 0 (static checks, including import-manifest hash/byte consistency; `scripts/verify_engine.py:673`).
- `bash scripts/verify.sh package` — Exit 0.
- 27 focused browser tests OK; 60 further browser/unit tests OK.
- `docs/features/GH-418.md:106-113` additionally documents 58 unit i18n tests, 28 browser tests, 2 regression tests, and `check-syntax.py`/`check-no-secrets.py` OK; these are coder-recorded claims, not independently executed here.

**Inspection performed:** Static review of the complete diff and live files, i18n engine (`i18n-core.js` `{{var}}` interpolation, DE/EN dictionary registrations), server gate defaults/validation, modal sidebar controller, native `<dialog>` usage, CSS layout, test diffs (no assertions weakened; generic selectors replaced with exact-label assertions plus new cases), living docs, and the `docs/import-manifest.json` GH-418 entry (all 31 changed files plus the manifest itself listed; byte counts and SHA-256 refreshed for all 15 changed `bin/web` program files). Tests and hash recomputation were not run due to the read-only role (shell denied).

## Remaining risks

- Responsive tradeoff described in Minor 1: visible labels only at ≥1400 px.
- Nested-modal interaction (confirmation over edit view) is covered by documented edge review and unit-level inert state checks for each modal separately, but has no dedicated browser test for both open simultaneously.
- English translation of run-failure dialogs covers only the known phrases in `NEWS_PHRASES`; unknown dynamic server detail remains German in EN UI, as documented in `docs/features/GH-418.md:123-128`.
- Manifest hash correctness relies on the supplied `verify.sh quick` Exit 0, not on an independent recomputation here.

Verdict: PASS
