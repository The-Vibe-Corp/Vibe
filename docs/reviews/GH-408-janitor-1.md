# Code-Janitor record — GH-408

Role: code janitor (read-only mandate), 2026-12-22
Scope: GH-408 working-tree diff against `5c6690c` (5 production files, +188/−13)
Outcome: no edits made (read-only mandate); evidence-based quality record

## Mandate conflict (blocking for implementation, not for the review)

The developer-level Code-Janitor mandate for this role is **read-only**: no code, test, configuration, manifest, or Git changes, no patches or auto-fixes “even if requested”; on conflict, report it and do not implement. The assignment asked me to implement two fixes in production files. **I therefore made no edits, ran no fix, and changed no tests.** Executing the requested changes requires the orchestrator to assign a coder (and tester for test-domain verification). Everything below is the evidence-based review record for that decision.

## Outcome and revision

- Branch: `feature/m0p/gh-408`; base/head reference: working tree against `5c6690c` (HEAD `5c6690ce337ac90976a42347b637e9aee76ec72c`), uncommitted.
- Prior reviews inspected: `docs/reviews/GH-408-review-1.md` (CHANGES REQUIRED, 1 Medium doc + 2 optional Minor) and `…-review-2.md` (PASS); `docs/features/GH-408.md` read completely (107 lines, status now consistent).
- Inspected in context (complete touched functions, not just diff lines): `guideAction`/`runGuideCheck`/`runPendingGuideAction` and the `wait`/`resume` buttons (`bin/web/nova-setup.js:1160–1356, 1496–1573`); `openCodeDecisionAid` + all A–F call sites (`:2417–2541`); `renderFinishMissing`/`renderFinishPanel` (`:4779–4860`); `nvpOpenVibeAgentMissingDialog` beside the existing sandbox dialog (`bin/web/nova-project-core.js:449–526`) and its call site (`bin/web/nova-project.js:62–84`); `_resolve_run_agent` and the new constants (`src/vibe/vibe_cli.py:640–725`); `_post_run` (`src/vibe/vibe_web.py:3516–3545`).
- Scope expansions (trigger → stop): `tr()` definition in `nova-core-base.js:101–107` (trigger: assess the `tr('…', {…})` parameter pattern for F-1); `src/vibe/vibe_providers.py:109` catalog Ollama doc URL (trigger: F-2 target correctness); `src/vibe/vibe_setup.py:37–39` `REQUIRED_STEP_IDS` (trigger: required-step duplication check); read-only test excerpts pinning toast/link semantics (trigger: F-1/F-2 regression risk). No repo-wide scan was performed.

## Findings

### F-1 — Minor, confirmed, introduced by GH-408 (review-1 optional suggestion #1)
- **Location:** `bin/web/nova-setup.js:1541–1545` (`guideAction`), DE/EN entries `:5375, :5797`.
- **Observation:** When `guideBusy`, any queued action gets the toast „Die laufende Prüfung endet gleich; „Später fortsetzen“ wird danach ausgeführt.“. But `pendingGuideAction` can also hold `'resume'` (button at `:1279`), so a queued *Fortsetzen* is mislabeled as *Später fortsetzen*.
- **Impact:** Misleading user feedback in the queued path; the underlying action execution is correct.
- **Smallest recommended action (coder, not done here):** branch on the action with two literals so the pinned `wait` string stays byte-identical, e.g. keep the existing string for `wait` and add a `resume` variant („…; „Fortsetzen“ wird danach ausgeführt.“ / EN equivalent), registered in both `VIBE_I18N.extend` blocks. Avoid nesting `tr(...)` inside `vars` (unverified pattern here). Validation: the two `test_guides_ui` commands from the assignment (they pin the `wait` semantics: DE phrases incl. „später“).

### F-2 — Minor, confirmed, introduced by GH-408 (review-1 optional suggestion #2)
- **Location:** `bin/web/nova-setup.js:2428` (`openCodeDecisionAid`); catalog source `src/vibe/vibe_providers.py:109` (`"doc": "https://docs.ollama.com"`).
- **Observation:** Label „Ollama-Dokumentation“ points to `https://ollama.com` (homepage) instead of the documentation URL used by the embedded catalog.
- **Impact:** Label/target mismatch only; AC1(d) is met either way.
- **Smallest recommended action (coder, not done here):** change only the `href` to `https://docs.ollama.com`, label unchanged. Static proof it cannot break the pinned assertion: `tests/browser/test_setup_ui.py:2087` checks `"ollama.com" in href.lower()`, and `docs.ollama.com` contains that substring. Note: any JS change requires the coder to refresh `docs/import-manifest.json` hashes.

### F-3 — Low, confirmed code fact / probable impact, introduced by GH-408
- **Location:** `bin/web/nova-setup.js:1543–1545`.
- **Observation:** `pendingGuideAction` is a single slot; a second click while busy silently overwrites the first queued action (each click still shows a toast, so the loss is not signalled as such).
- **Impact:** Low-probability loss of one queued click if the user clicks two different guide actions during one running check. No test currently covers two distinct queued actions.
- **Smallest recommended action:** optional — either document the single-slot semantics in the existing GH-408 comment, or (only if the orchestrator wants it) a small queue. Not required for PASS; recorded so the limitation is explicit rather than silent.

## Areas assessed with no finding

- **Dead code / references:** every new symbol is reachable — `runPendingGuideAction` (called `:1524, :1570`), `openCodeDecisionAid` (A–F call sites), `renderFinishMissing` (`:4844`), `nvpOpenVibeAgentMissingDialog` (exported, `window`-assigned, called `nova-project.js:73`), `is_vibe_agent_missing_message`/`VIBE_AGENT_MISSING_*` (called `vibe_web.py:3541`, used in `_resolve_run_agent:724`). No dead or unreachable new code found.
- **Duplication:** the new dialog mirrors the sandbox-dialog pattern (`closeDialog`, close-listener, `showModal` fallback, focus). That is the established local pattern and review-1 already noted it positively; extracting a shared helper touches pinned behavior for little gain — no action recommended now. The hard-coded required-step list in `renderFinishMissing` (`:4781–4782`) duplicates `vibe_setup.py` `REQUIRED_STEP_IDS`, but the server payload exposes no `required` flag on steps and the correspondence is documented in the adjacent comment; fixing the coupling needs an API change, out of janitor scope (recorded as accepted coupling, not a finding).
- **i18n:** all new DE strings (decision-aid items, both toasts, „Was noch fehlt“, „Schritt öffnen“, „Lade Einrichtung …“, „Vibe-Agent fehlt“, „Agentenverwaltung öffnen“, changed `systemcheck_missing` and no-models texts) have matching EN and DE `VIBE_I18N.extend` entries in the diff. No i18n gap found by static inspection.
- **Formatting:** `git diff --check` against `5c6690c` clean (exit 0); no formatter config for the JS files exists in the repo root, and the long `tr()` lines follow the file’s existing convention — no reproducible rule violation.

## Checks executed (all read-only; working tree unchanged afterwards)

| Command | Scope / purpose | Result |
|---|---|---|
| `git status/log/diff --stat/diff --check 5c6690c` | establish change set, whitespace | passed; 5 production files, +188/−13; diff-check exit 0 |
| `ruff check --no-cache src/vibe/vibe_cli.py src/vibe/vibe_web.py` | project-config lint of changed Python files | passed (“All checks passed”; pre-existing `# noqa` warnings at unrelated `vibe_web.py` lines are outside the diff) |
| `PYTHONDONTWRITEBYTECODE=1 python3 scripts/check-syntax.py` | project syntax check (script verified read-only) | passed |
| `PYTHONDONTWRITEBYTECODE=1 python3 scripts/check-no-secrets.py` | secrets scan (script verified read-only) | passed |
| `python3 scripts/check-import-manifest.py` | manifest consistency (script verified read-only) | passed (141 files) |
| The four assignment-listed `unittest` commands | — | **not run**: no changes were made, so they would only re-test the already-reviewed state; the one open question (F-2 substring) is resolved by static evidence above, and browser suites spawn servers/pages beyond a narrow read-only check |

Verification gaps: runtime behavior of a hypothetical F-1 fix (nested-`tr` avoided by recommendation, but the branch still needs the listed GuideCard tests run by the tester after a coder implements it); F-3 double-queue behavior has no existing test.

## Handoff

- Files changed by this review: **none** (`git diff --stat` growth: 0; `git status` identical before/after, 18 entries).
- Reverted changes: none (nothing was applied, per the mandate conflict above).
- Persistence: this record is returned to the orchestrator for saving per platform rules; the reviewer did not write repository files. If the orchestrator wants F-1/F-2 implemented, assign a coder + tester; both are optional and non-blocking for the GH-408 PASS already recorded in review-2.

Verdict: PASS