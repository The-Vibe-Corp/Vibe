# Independent Review — GH-376 "Einheitliche UI-Sprache" (round 1)

## Summary

The change set implements the ticket substantively: a real foreign-language
detector test covers all five required surfaces in both `en` and `de`,
exceptions are allowlisted and documented, backend text follows the effective
UI language, and German contracts (CLI console, dictionary identity values,
option constants) are preserved. Test diffs are language pins, not weakened
assertions.

One meaningful defect remains: in English UI mode the barrier
(blocked-package) question still embeds a hardcoded German reason from the
runner, producing a mixed-language question that the new test does not
exercise. No shell/run-command tool was available to me, so verification
scripts could not be re-run; findings below are from static inspection of the
full change set against the baseline copy.

Finding counts: Critical 0, High 0, **Medium 1**, Minor 2 (suggestions).

## Acceptance criteria

1. **Automated test checks Setup, Preflight, Toasts, Sandbox texts and
   Project Guide in `en` and `de` for foreign language — PARTIAL / NOT FULLY
   VERIFIED.**
   - `tests/unit/test_ui_language_consistency.py:652-701` self-checks the
     detector in both directions (it is not a no-op; documented red runs: 72,
     then 14, then 17 failures).
   - Surfaces covered: Setup (`:707-805`, `:811-937`), Preflight
     (`:943-1016`), Toasts (`:1295-1392`), Sandbox (`:1537-1615`), Project
     Guide (`:1622-1735`), plus chat answers, default language, runner
     headings.
   - Gap: the barrier-question body test (`:538-550`) builds its own
     localized `reason` from `preflight_errors`, not the real runner-supplied
     reason — see Finding 1.

2. **Known exceptions documented — PASS.**
   - `tests/unit/test_ui_language_consistency.py:55-63` and `:128-142`
     (allowlist + rationale); `docs/features/current/ui-shell.md:196-211`
     ("Language and settings") lists role names, identically-spelled words,
     technical identifiers, and the SPEC.md-heading boundary.

## Findings

### Required fix

1. **Medium — English barrier question leaks a hardcoded German reason.**
   `src/vibe/vibe_runner.py:1964-1966` passes
   `"Reparaturlimit für %s nach %s Runden erreicht. %s"` as `--reason` into
   `command_barrier` (`src/vibe/vibe_packages.py:1830-1837`) →
   `assist_barrier()` → `_barrier_text()`, which in English mode concatenates
   it verbatim as `"Reason: " + reason_text` (`src/vibe/vibe_packages.py:1196`)
   and as `Grund:` in German (`:1215`). With UI language `en`, a blocked
   package therefore shows a mixed-language question ("Reason: Reparaturlimit
   für … erreicht."), contradicting the ticket's "Alle Texte folgen der
   gewählten UI-Sprache". The new test misses this because it feeds a
   self-localized reason (`tests/unit/test_ui_language_consistency.py:540-550`).
   The runner line is pre-existing, but the newly bilingual `_barrier_text`
   exposes it as a regression. **Correction:** localize the reason at the seam
   (pass a structured code/params and translate it, or resolve the effective
   UI language in the runner path and build the reason accordingly), and
   extend the barrier test to exercise the real runner-supplied reason string
   rather than a synthetic one.

### Optional suggestions (do not block)

2. **Minor — manifest entry omits a changed file.**
   `docs/import-manifest.json:5-26` (GH-376 `dateien`) lists all
   production/test/doc files but not `docs/known-issues.md`, which was changed
   (GH-376 section added at `docs/known-issues.md:107-111`; absent in
   baseline). Docs are not hash-tracked, and the check reportedly passed;
   adding the file to the entry would make "listing what changed" complete.

3. **Minor — `_post_questions` treats any non-`en` `lang` as German.**
   `src/vibe/vibe_web.py:3093-3105`: an unsupported `lang` (e.g. `fr`) falls
   into the German branch instead of the configured/default language.
   Frontends only send `en`/`de`, so no live impact; validating `lang` against
   `vibe_ui_config.LANGUAGES` would be more robust.

## Verification evidence and limits

- Production changes inspected against baseline: `vibe_packages.py`
  (`ui_language()` at `:118-135`, localized `preflight_errors`/`_assist_text`/
  `_barrier_text`, German CLI pin at `:1725`), `vibe_runner.py`
  (phase-aware heading at `:2684-2702`, removed call-site sentence at
  `:4779-4782`), `vibe_web.py` (`_ANSWER_OPTION_EN` at `:1028-1033`,
  `_post_questions` at `:3093-3105`), and all six JS files (widgets `bt`
  options + `lang` payload at `:509/:534`; chat `lang` payload at
  `:679-680`; setup security codes and guide `tr()` at `:43-78/:3837-3864`;
  project-status guide `tr()` at `:125-145/:200-201`; dictionary entries in
  `i18n-*-2.js`).
- Test diffs: `runner_support.py:93` adds `vibe_ui_config.py` to the fake
  toolchain; `test_preflight.py`, `test_run_control.py`,
  `test_agent_management.py`, `test_worknotes_sync.py` pin
  `language="de"`/`ui.json` with comments and unchanged assertions;
  `test_questions.py:563` legitimately updates the expected message to the
  English default. No skip or assertion weakening found.
- Docs: `docs/features/GH-376.md` matches the code; browser-suite failures
  are reported honestly in `GH-376.md:107-119` and
  `docs/known-issues.md:107-111`.
- **Limits:** The `shell` tool was permission-denied and no run-command tool
  exists in the Code Mode catalog, so I could not execute
  `python3 scripts/check-import-manifest.py`, `check-syntax.py`,
  `check-no-secrets.py`, or any test myself, nor run `git diff`. I relied on
  the supplied check output and reconstructed the change set by reading
  worktree files against `<worktree>-baseline`. Byte counts/SHA-256 values in
  `docs/import-manifest.json` were not independently recomputed.

Verdict: CHANGES REQUIRED
