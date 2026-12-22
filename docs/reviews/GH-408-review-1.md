# Independent Review — GH-408 (round 1)

Reviewer: independent code reviewer (read-only), 2026-12-22
Scope: working-tree diff against start commit `5c6690c`, including new `docs/features/GH-408.md`

## Summary

The change set (working-tree diff against start commit `5c6690c`, including new `docs/features/GH-408.md`) implements all five acceptance criteria with bilingual DE/EN coverage and follows the existing architecture. AC1–AC5 are fully covered by implementation and browser/unit tests; no security defects, no weakened assertions, no deleted contracts, and an accurate import manifest were found. One Medium documentation defect remains: `docs/features/GH-408.md` still records an obsolete failing test expectation that the final test code and observed results no longer have.

Finding counts: **Critical 0 · High 0 · Medium 1 · Minor 2 (suggestions)**

## Acceptance Criteria

| AC | Status | Implementation location | Verification evidence |
|---|---|---|---|
| AC1 — OpenCode decision aid (DE+EN, states A–F, D tested) | PASS | `bin/web/nova-setup.js:2417-2431` (`openCodeDecisionAid`), inserted at `:2440, :2449, :2474, :2482, :2500, :2523`; EN/DE extend blocks `:5374-5381`, `:5796-5803` | `tests/browser/test_setup_ui.py:1840-2097` checks state D in both languages for (a) minimum/OAuth/vault/optional model, (b) no key copying/payment details/free model, (c) no Vibe provider costs/provider prices/table price+data terms/local catalog/without guarantee, (d) Ollama free+local/install/launch/OpenCode setup/https link/`ollama.com`/explicit “still needs a connected provider”/no “Ollama alone is enough” promise. Language-scoped assertion at `:2001-2005` (`"mindestens"` for DE, `"at least one connected provider"` for EN). Supplied result: AC1–AC5 bundle 6 tests OK; `test_setup_i18n` parity OK. |
| AC2 — Visible “Continue later” toast + no lost click during check | PASS | `bin/web/nova-setup.js:1524, :1532-1547` (`pendingGuideAction`, immediate queue toast), `:1555-1559` (wait success toast), EN/DE `:5372-5373`, `:5794-5795` | `tests/browser/test_guides_ui.py:848-934` verifies toast + collapse in DE/EN and feedback/processing for a click during a delayed check; resume/skip persistence suite 9 tests OK (supplied). |
| AC3 — No usable models names minimum + keeps OpenCode link | PASS | `bin/web/nova-setup.js:3074-3080`, EN/DE `:5412`, `:5468` | `tests/browser/test_setup_vibe_agent_ui.py:290-345` asserts exact DE/EN minimum phrase, OpenCode step reference, `href='#/setup/opencode'` and navigation; supplied result: bundle + full file (9 tests) OK. |
| AC4 — Finish “Was noch fehlt” with step name, message, jump control | PASS | `bin/web/nova-setup.js:4779-4808`, `:4810-4820` (loading state), `:4844`, EN/DE `:5370-5371`, `:5792-5793`; aligned `systemcheck_missing` at `:45`, `:5049`, `:5471` | `tests/browser/test_setup_ui.py:3334-3527` verifies each open required step's name, current server/localized message, row-specific jump tab selection, and no list + `erledigt` state once all steps are done/skipped; supplied result: bundle + `test_setup_completion_ui` OK. |
| AC5 — `vibe_agent_missing` stable error + agent management dialog | PASS | `src/vibe/vibe_cli.py:654-668, :724`; `src/vibe/vibe_web.py:3541-3544`; `bin/web/nova-project-core.js:493-522`; `bin/web/nova-project.js:72-76, :667-668, :772-773` | `tests/unit/test_run_control.py:4528-4553` asserts HTTP 400, `error.code`, message equality and no started run; `tests/browser/test_project_ui.py:971-1052` asserts server message, exact primary button label/class, and navigation to `#/agents`; supplied result: unit + browser runs OK. |

## Findings

### Required fix

**Medium — Stale verification record in `docs/features/GH-408.md:3, 94, 101-110`**
- **Evidence:** The document says `Status: implemented; one test expectation open`, its verification table claims `tests/browser/test_setup_ui.py::OpencodeStepUITest.test_decision_help_explains_minimum_beginner_path_costs_and_ollama` has a *failing English subtest* on `assertIn("mindestens", lowered)`, and its “Open test point” section instructs the tester to scope that assertion. In the delivered code the assertion is already language-scoped (`tests/browser/test_setup_ui.py:2001-2005`: `if language == "de"` → `"mindestens"`, else → `"at least one connected provider"`), and the supplied test output for the AC1–AC5 bundle is green (6 tests OK).
- **Consequence:** The feature doc reports a non-existent failure and an open defect, contradicting the actual test and verification evidence; this misleads maintainers and fails the AGENTS.md requirement to record accurate outcome/verification results.
- **Recommended correction:** Change the status to implemented/verified, replace the row at line 94 with the green DE+EN result, and remove the obsolete “Open test point” section (or replace it with a brief note that the minimum assertion is language-scoped). No production or test code change is needed.

### Optional suggestions (non-blocking)

**Minor — `bin/web/nova-setup.js:1545`:** The queue toast always says `„Später fortsetzen“ wird danach ausgeführt.` even though `guideAction` also handles `'resume'` (`:1279`). Consider wording generic to the queued action, since `pendingGuideAction` can hold either action.

**Minor — `bin/web/nova-setup.js:2428-2430`:** The label `Ollama-Dokumentation` / `Ollama documentation` points to the homepage `https://ollama.com` rather than a documentation page (e.g. `https://docs.ollama.com`). AC1(d)'s https-link requirement is met and the test accepts `ollama.com`; this is only a label/target precision improvement.

## Positive observations

- Decision-aid claims are consistent with the local catalog (`data/models.json` `preis.status: "kostenlos"`), the existing model table (`nova-setup.js:2349-2352` free-offer caveat, `ohne Gewähr`), and the AC wording; the Ollama caveat explicitly prevents the false impression that Ollama alone completes the step.
- `nvpOpenVibeAgentMissingDialog` mirrors the existing sandbox error dialog pattern, uses `el()` text nodes (no `innerHTML`), `rel="noopener noreferrer"` on the external link, and `NV.navigate('#/agents')` consistent with `nova-core-shell.js:36`.
- `is_vibe_agent_missing_message()` centralizes the CLI message; `_post_run`'s `out.update(extra)` cleanly overrides `error.code = "rejected"`; server messages remain `redact()`-ed.
- `renderFinishMissing()` uses the server's exact required-step set (`vibe_setup.py:37-39`), localized step names/messages, and `selectStep(stepId, false, true)`; `systemcheck_missing` wording was aligned with the server message rather than deleting a tested contract.
- Full 16-file manifest entry with byte sizes/hashes matches `scripts/verify.sh quick` "141 Dateien stimmen mit docs/import-manifest.json überein"; no gate or threshold was modified.

## Test-evidence assessment

All checks cited are **supplied orchestrator-observed results**; I did not execute tests or checks (read-only review). They cover the relevant behavior: 7 new cases were red before implementation, then the AC1–AC5 bundle (6 tests), unit i18n/run-control (22 tests), regression bundle (9 tests), `GuideCardTests` (14 OK; one transient focus timeout green on isolation/rerun), `test_setup_systemcheck` (40 OK), `test_ui_language_consistency` (1 OK), and final `bash scripts/verify.sh quick` exit 0. Note that `quick` is static (manifest, syntax, secrets) and does not run Python/JS suites; behavioral evidence rests on the unittest runs above. Browser assertions exercise real rendered text, links, tab selection, and navigation, and the AC1 minimum assertion is properly scoped by language — no assertion was weakened to obtain a pass.

Verdict: CHANGES REQUIRED