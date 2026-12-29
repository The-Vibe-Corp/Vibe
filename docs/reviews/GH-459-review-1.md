# Review Report — GH-459 (round 1)

**Change set reviewed:** all uncommitted changes in `/var/log/custom/vibe-dev/worktrees/vibe-GH-459-w_w37_g3` (branch `feature/korbat/gh-459`, start `c77012e`): production files `bin/web/i18n-core.js`, `i18n-de-1.js`, `i18n-en-1.js`, `nova-core-base.js`, `nova-project.js`, `src/vibe/vibe_ui_config.py`, `vibe_web.py`, `vibe_guide.py`; tests `tests/unit/test_i18n.py`, `test_project_guide.py`, `test_ui_language_consistency.py`, `tests/browser/test_demo_ui.py`, new `tests/browser/test_language_ui.py`; docs `docs/features/GH-459.md` (new), `current/ui-shell.md`, `current/projects.md`, `README.md`, `docs/import-manifest.json`. Reviewed via `git status --short`, `git diff`, and file reads; no files modified.

**Material evidence gap:** I could not execute tests (read-only reviewer; shell limited to git). All test results below are **supplied evidence** from coder/tester runs, not independently reproduced. Static review did independently confirm or contradict several claims, as noted.

## Criteria assessment

**C1 — Fresh install starts in browser language (de-DE→de, en-*→en): SATISFIED.**
Server side: `negotiate_language()` (vibe_ui_config.py) parses q-weighted Accept-Language with sensible fallbacks; `resolve_request_language()` (vibe_web.py) runs on `GET /` and `GET /api/language`, persists only when no valid stored language exists and a supported locale is negotiated, and never overwrites a saved choice. Frontend: `readBrowser()` adds `navigator.languages`/`navigator.language` below meta and localStorage (i18n-core.js). Evidence: supplied green runs of `FreshLanguageNegotiationTest` (real isolated server processes; page meta/API/backend-diagnostic agreement; stored-language precedence; origin-guard rendering) and `I18nMetaPriorityTest` navigator cases (40 OK), plus browser `FreshLanguageBrowserTest` (4 OK: de-DE, en-US, stored-wins both directions, all with `<html lang>`/meta/API assertions). Repurposing the old "fresh profile defaults to English" test is a legitimate contract change per this ticket, not a weakened check; the no-meta/no-storage/no-browser→en case is retained.

**C3 — German-generated SPEC.md uses German headings: SATISFIED.**
`HEADINGS` table, localized `_new_spec`/`_readme`/placeholders, `_heading_candidates` legacy lookup in `state`/`apply`. Evidence: supplied `ProjectGuideLanguageTest` (61 OK incl. 2 skipped) and the API-level German generation test; tests assert exactly 8 headings, no English headings in German output, no duplication when updating legacy English-heading SPECs (8-section count), and both-direction readability. Legacy compatibility is genuinely exercised, not weakened.

**C4 — Unit/browser tests verify initialization and absence of mixed language: PARTIALLY MET.** Initialization is well covered (C1). The mixed-language checks exist but are incomplete for C2 (below), and one doctor test validates a string production never emits.

**C2 — English mode has no German fragments in systemcheck, project card, demo tour: NOT MET.** See blocker.

## Blocker

**HIGH — English mode still leaks German diagnostics on multiple surfaces (C2 unmet), and key coverage was derived from test fixtures rather than production strings.**

1. **Systemcheck doctor hint, missing opencode (ticket-named fragment `'opencode wurde nicht gefunden'`).** Production emits `f"{info['name']} wurde nicht gefunden ({target}; PATH prüfen oder installieren)."` (vibe_harness.py:271) with `HARNESSES["opencode"].name == "opencode"` (vibe_harness.py:49), so the real doctor hint is **"opencode wurde nicht gefunden (opencode; PATH prüfen oder installieren)."** (wired via vibe_cli.py:2368/2383 → rendered through `bt()` in nova-setup.js:506). Neither added key matches it: i18n-en-1.js:479 uses capital "OpenCode …(opencode; …)" (matches no production string — dead key), and :480 covers only the `(PATH prüfen…)` variant without "(opencode; ". `bt()` finds no exact key and `NEWS_PHRASES` has no matching phrase, so the German hint renders verbatim in English mode in exactly the common fresh-install state the ticket names. **Required fix:** add the exact key for the real probe string (and audit the Pi/target variants against the f-string), and re-drive `DoctorDiagnosticsLanguageTest` with a real probe (`runner` returning 127, as `test_missing_opencode_model_listing_error_is_localized` correctly does for `vibe_opencode.list_models`) instead of the fabricated `{"name": "OpenCode", …}` definition/message, which masks the gap.

2. **Related untranslated variant:** vibe_setup_opencode.py:562 `"OpenCode wurde nicht gefunden (PATH prüfen oder installieren)."` (auth-list error, opencode setup view) has no key; its capitalized display name variant is not covered by any dictionary entry.

3. **Further leaked surfaces (per the supplied second-pass findings; consistent with the root cause above):** toast/notification texts beyond the three added `NEWS_PHRASES`, ticket-board/badge and run-overlay texts, `sandboxed.js` and `workflow_tabs` texts, the origin-guard JSON `detail` message field that bypasses `bt()` on some paths, and frontend `tr()` source keys never inserted into the dictionaries (`'Kein Treffer'`, `'Ein Problem ist aufgetreten.'`, `'Antwort gespeichert.'`, search-view AGENTS.md texts) — these render as German in English mode.

4. **Test-evidence quality:** the demo-tour browser check is partly vacuous because tour/boilerplate strings coincide with the detector's ticket-content exemption, and doctor labels are covered only via the `NV_DOCTOR_LABELS_EN` table path while hints (the actual leak path) rely on `_bt` with fixture strings. Coverage must target the production rendering paths (`bt(hint)`, raw backend messages) with real backend strings.

**Required fix:** enumerate production backend strings from the emitting sites (vibe_harness, vibe_cli doctor, vibe_setup_opencode, vibe_web guard/notifications) and add exact keys for each rendered path; extend the consistency tests to use real backend output rather than hand-written messages; add the missing frontend dictionary entries.

## Minor / suggestions (non-blocking)

- **Suggestion:** `GET /` is a public route and persists `ui.json` pre-auth on a fresh state; an unauthenticated (allowlisted) client can set the installation language. Sanctioned by the ticket's "persist initial value" design and documented in GH-459.md, but consider restricting the persisting write to authorized/first-setup requests. Single write, cosmetic impact.
- **Suggestion:** remove dead code `STEP_TITLES` (vibe_guide.py:148, unused) and the unused key `"opencode installieren"` (only in test fixture/dicts).
- **Suggestion:** the manifest entry lists `docs/reviews/GH-459-review-1.md` before it exists; ensure the report is saved there so later manifest checks stay green.

## Strengths

- Initialization design is coherent across server and frontend, with explicit stored-choice precedence verified end-to-end (unit + real-browser tests with isolated servers; no leakage between cases).
- SPEC.md heading localization keeps the legacy English contract readable without duplication, tested in both directions and through the API with language restore.
- Docs are proportionate and honest: GH-459.md records the persisted-negotiation decision, the backend-stays-German design, the full-gate status, and limitations; living docs (`ui-shell.md`, `projects.md`) updated; manifest hashes/bytes refreshed.

## Verification assessment

- Supplied red runs before implementation (test_i18n 11 failures; test_ui_language_consistency 21+1; test_project_guide 4; test_language_ui 2) and focused green runs (40/61/4/44/4/1/38 OK; check-syntax OK; check-import-manifest OK; `verify.sh quick` exit 0) — accepted as supplied, not reproduced here.
- Full gate `verify.sh full` exit 7 with 9 failures — all reported as pre-existing and reproduced on the unchanged baseline copy (including the pre-existing `ToastLanguageTest.setUpClass` error); all GH-459 unit cases pass. Accepted as supplied. Note: the package is therefore **not gated green**; the orchestrator must decide on baseline handling for the pre-existing failures (no baseline file was changed, per evidence). This does not block on GH-459's own scope.
- C2 failure findings above were **independently confirmed by static inspection** (string comparison of dictionary keys against production emission sites), not just accepted from supplied notes.

## Limitations

Read-only review; no test execution; toast/board/sandboxed/workflow-tabs leak items accepted as supplied second-pass findings without re-verification; browser-suite behavior beyond the listed tests not assessed.

Verdict: CHANGES REQUIRED
