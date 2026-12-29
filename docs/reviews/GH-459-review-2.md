# Review Report — GH-459 (round 2, follow-up to docs/reviews/GH-459-review-1.md)

**Scope:** re-inspected the full uncommitted change set in the worktree (`git status --short`, `git diff`, file reads). Since round 1 the diff changed in: `bin/web/i18n-de-1.js`, `i18n-en-1.js`, `nova-core-base.js` (dictionary/NEWS_PHRASES), `src/vibe/vibe_guide.py` (dead `STEP_TITLES` removed), `tests/unit/test_ui_language_consistency.py` (real-path diagnostics tests), `tests/browser/test_demo_ui.py` (strengthened demo assertions), `docs/import-manifest.json`, `docs/features/GH-459.md`. `vibe_web.py`, `vibe_ui_config.py`, `i18n-core.js`, `nova-project.js`, `tests/unit/test_i18n.py`, `test_project_guide.py`, `tests/browser/test_language_ui.py`, and the living docs are unchanged from round 1 (unchanged manifest hashes confirm).

## Blockers from round 1 — resolved

**High — English-mode German diagnostic leaks / fixture-derived coverage: RESOLVED.**

- **Real production strings now covered.** I re-verified every emission site against the new dictionary/NEWS_PHRASES entries: harness probe missing/timeout/exit/unknown-version for opencode and Pi (vibe_harness.py:271–300, list_models :554–560) via the new generic phrase pairs (`' wurde nicht gefunden ('`, `'; PATH prüfen oder installieren).'`, `' (PATH prüfen oder installieren).'`, `'Zeitüberschreitung: '`, `' antwortet nicht innerhalb von '`, `' endete mit Exit '`, `' ist vorhanden, die Version wurde aber nicht erkannt: '`); the dead capital "OpenCode …(opencode; …)" key was removed; vibe_setup_opencode strings (`STATE_MESSAGES` A/B/C/D/E/F/X :113–122, `_harness_view`/`_probe_view` fallbacks :815/:839/:842/:853/:860/:863, auth-list error :562) now have exact keys; doctor dynamic labels/hints (vibe_cli.py:2303/2354/2371/2438/2447/2464/2491/2223) via exact keys and new `NEWS_PHRASES` pairs.
- **Tests now drive real production paths.** `DoctorDiagnosticsLanguageTest` no longer mocks `definition`/`probe` or fabricates messages: it runs real `vibe_cli.doctor_entries` with real `vibe_harness.definition`/`probe` (only process boundaries mocked: `vibe_opencode.run_command` — confirmed to be the actual `_run` fallback at vibe_harness.py:179 — plus `which`/`disk_usage`), across unknown-installed/missing/timeout/error and Pi-missing, with a widened German-remainder list and an added evals-diagnostics rendering path (`nvEvalBackend` = `bt`). New real-path tests cover `vibe_harness.probe` (both harnesses × 4 outcomes), `vibe_harness.list_models("pi")`, `vibe_setup_opencode._auth_list_default`, and `SetupOpencodeDiagnosticsLanguageTest` drives `_probe_view`/`_harness_view` fallback diagnostics. The round-1 masking pattern is gone.
- **Origin guard / claimed round-1 leaks.** `_error()` (vibe_web.py:1895) puts the same message in `error.message` and top-level `message`; the existing origin-guard test covers the message and the tester's re-check is consistent with this worktree — I verified `'Kein Treffer'`/`'Ein Problem ist aufgetreten.'` do not exist and there is no `sandboxed.js`/`workflow_tabs` file here; `'Antwort gespeichert.'` is already translated (i18n-en-2.js:137).
- **Demo tour evidence.** The browser regression now asserts explicit English content (banner buttons/labels, all six station titles, "Stop N of 6" progress, locked explanations) plus no-umlaut, no-German-function-word, explicit German-fragment and `foreign_hits` checks — the round-1 "vacuous" concern is addressed.

## Criteria re-assessment

- **C1 (fresh install browser locale):** unchanged; PASS (server negotiation + frontend navigator fallback, stored choice wins, unit + browser evidence from round 1).
- **C2 (no German fragments in systemcheck/project card/demo tour in English):** now PASS — real-path unit tests plus strengthened browser test cover the previously leaking surfaces.
- **C3 (German SPEC.md headings):** unchanged; PASS.
- **C4 (tests verify initialization and no mixed language):** PASS — 50 module tests (all GH-459 cases pass; only the pre-existing `ToastLanguageTest.setUpClass` fixture error remains, reproduced on baseline), 101 i18n+guide tests, 5 browser tests, i18n_coverage/setup_i18n 38 OK — all supplied evidence; the critical rendering-path logic was independently re-verified by static inspection.

## Housekeeping

Dead code/key cleanup (`STEP_TITLES`, `"opencode installieren"`) confirmed removed; manifest entry and hashes refreshed for the round-2 files; GH-459.md verification table and the nine documented pre-existing full-gate failures updated consistently (4609→4614 = +5 new tests; same failing modules, none GH-459-related).

## Minor suggestions (non-blocking)

- **Suggestion:** the new generic `NEWS_PHRASES` fragments (`' ist vorhanden.'`, `' installiert ('`, `'-Version '`) will also substitute inside unrelated free-text backend messages in English mode; this matches the established bt() pattern and current tests pass, but future backend wording changes must keep these pairs in sync (maintenance note, consider a comment in nova-core-base.js).
- **Suggestion (carried over, unchanged):** public `GET /` persists the negotiated language to `ui.json` pre-auth on a fresh state; documented design decision, cosmetic impact only.

## Limitations

All test results are supplied, not executed by me (read-only reviewer); the rendering-path claims were verified statically against production code. Full gate remains red on the same nine pre-existing failures documented in GH-459.md and reproduced on the baseline copy — outside this package's scope, no baseline file changed.

Verdict: PASS
