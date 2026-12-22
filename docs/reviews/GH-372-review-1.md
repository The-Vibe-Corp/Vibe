# Code Janitor Quality Pass — GH-372 "Standardrollen und Standardteam im Setup, Preflight"

Record of the end-of-package janitor round (code quality only, no independent
review). The independent review of record is
[GH-372-review-2.md](GH-372-review-2.md).

## Outcome and revision

- Reviewed the uncommitted GH-372 change set on branch `feature/m0p/gh-372`
  (start commit `ef762c6`). The repository was treated as read-only except
  the corrections listed under "Files changed by the janitor", the
  required import-manifest refresh and this record.
- The package has no acceptance blocker; the corrections below are wording
  and duplication cleanups.

## Scope and expansions

- Inspected: `git status`, the full working-tree diff, and the full context
  of the changed production code: `src/vibe/vibe_setup_opencode.py`
  (`DEFAULT_AGENTS`, `_create_default_agent`, `_default_agent_exists`,
  `_apply_model_default`, new `ensure_standard_setup`, `_action_select_model`),
  `src/vibe/vibe_setup_vibe_agent.py` (`create()`), `src/vibe/vibe_packages.py`
  (`_assist_text`), `bin/web/nova-widgets.js` (`NV.linkedText`,
  `NV.questionCard`), `bin/web/nova-chat.js` (`chatQuestionCard`) and
  `bin/web/nova.css`; the docs edits
  (`docs/features/GH-372.md`, `docs/features/README.md`,
  `docs/features/current/agents-models.md`, `docs/features/current/runner.md`,
  `docs/features/current/ui-shell.md`, `docs/known-issues.md`) and
  `docs/import-manifest.json`.
- Test files were inspected for contract only; none was modified.
- Expansions: none. No repository-wide scan, no full CI run and no browser
  suites were run by this reviewer.

## Prioritized findings

1. **Low (code) — wrong docstring on `_create_default_agent`.**
   - Stable ID: F1; priority: low; revision: working tree (start `ef762c6`);
     path: `src/vibe/vibe_setup_opencode.py:263-264`; symbol:
     `_create_default_agent`.
   - Observation (confirmed): the docstring said "Legt den
     dokumentierten Standardagenten coder/reviewer/tester an.", but the
     function creates exactly one agent, the one named by its `agent`
     argument (`description, prompt = DEFAULT_AGENTS[agent]` followed by a
     single `vibe_agents.agent_write("global", agent, text, create=True)`).
   - Affected behavior/contract: misleading contract for a new helper;
     maintenance (wrong expectations when reading the module).
   - Smallest action: name the single agent in the docstring.
   - Validation: `ruff check`, `check-syntax.py` and the focused unit suites
     re-run (all OK); no behavior change.

2. **Low (docs) — wrong CSS bullet count in the GH-372 record.**
   - Stable ID: F2; priority: low; revision: working tree (start `ef762c6`);
     path: `docs/features/GH-372.md:50`; symbol: the CSS bullet.
   - Observation (confirmed): the bullet said "two anchor colour rules for
     question text", but the diff adds one rule with two selectors:
     `.nv-question-text a, .nv-chat-question-text a { color: var(--nv-primary); text-decoration: underline; }`.
   - Affected behavior/contract: factual error in the package record.
   - Smallest action: describe one rule with two selectors.
   - Validation: re-read of the bullet; docs are outside the import
     manifest scope.

3. **Low (code) — duplicated standard agent list in `ensure_standard_setup`.**
   - Stable ID: F3; priority: low; revision: working tree (start `ef762c6`);
     path: `src/vibe/vibe_setup_opencode.py:343` and `:394`; symbol:
     `ensure_standard_setup`.
   - Observation (confirmed): the same three names were hardcoded twice with
     different orders: `standard = ("coder", "reviewer", "tester")` at line
     343, while the default-team loop iterated
     `("coder", "tester", "reviewer")`.
   - Affected behavior/contract: duplication of the standard agent set;
     the two orders disagree, so a future edit of one list can desynchronize
     the other.
   - Smallest action: keep one tuple and iterate it in both places.
   - Validation: re-run of the affected unit suites (all OK). The unified
     tuple is `("coder", "tester", "reviewer")`, matching the ticket's
     standard-team order and the previous team-loop order, so the default
     team member order is unchanged; the order of the `created`/`updated`
     lists follows the new tuple order (no test pins that order).

## Checks with outcome

- `python3 -m unittest tests.unit.test_setup_opencode tests.unit.test_setup_vibe_agent` → `Ran 101 tests in 25.598s — OK`.
- `python3 -m unittest tests.unit.test_preflight` → `Ran 60 tests in 95.439s — OK`.
- `python3 -m unittest tests.unit.test_teams` → `Ran 53 tests in 5.357s — OK`.
- `python3 -m unittest tests.unit.test_ui_language_consistency` → `Ran 30 tests in 0.419s — OK`.
- `python3 -m unittest tests.unit.test_chat` → `Ran 36 tests in 1.062s — OK`.
- `python3 scripts/check-import-manifest.py` → `OK: 141 Dateien stimmen mit docs/import-manifest.json überein.` (exit 0).
- `python3 scripts/check-syntax.py` → `OK: 234 Python-, 8 Bash- und 14 JSON-Datei(en) syntaktisch geprüft.` (exit 0).
- `ruff check src/vibe/vibe_setup_opencode.py` → `All checks passed!`.
- `node --check bin/web/nova-widgets.js` and `node --check bin/web/nova-chat.js` → syntax OK.
- In-memory stub of `vibe_agents`/`vibe_teams` used to inspect `ensure_standard_setup` on a fresh state with `model="m1"`: `created == ['coder', 'tester', 'reviewer']`, roles `{coder: coder, tester: tester, reviewer: reviewer}`, default team members `['coder', 'tester', 'reviewer']`, while the created agent files carry `model: m1` and the new team entries carry `model: ""`.

Not run (not authorized for this reviewer): `bash scripts/verify.sh quick`, `bash scripts/verify.sh package` and the browser suites.

## Files changed by the janitor

1. `src/vibe/vibe_setup_opencode.py`
   - Line 264: `_create_default_agent` docstring corrected to "Legt den Standardagenten ``agent`` aus DEFAULT_AGENTS an." (it creates one agent, not the three).
   - Line 343: `standard = ("coder", "tester", "reviewer")` (was `("coder", "reviewer", "tester")`).
   - Line 394: `for name in standard:` (was the duplicated `for name in ("coder", "tester", "reviewer"):`).
2. `docs/features/GH-372.md`
   - Lines 50-51: CSS bullet reworded to "one rule styles anchors in the question text, for `.nv-question-text a` and `.nv-chat-question-text a`.".
3. `docs/import-manifest.json`
   - Lines 4096-4100: refreshed `bytes`/`sha256` for `src/vibe/vibe_setup_opencode.py` (bytes 59673, sha256 `050906702adc13b45aaf71daefb81dd8335a9f70fab78ef1106b01d710e929b0`).

## Deliberately left alone

- **Default team entries for newly created standard agents carry `model: ""`** although the created agent files carry the selected model. Evidence: the stub run above (agent files `model: m1`, new team entries `model: ""`). `_apply_model_default` writes the selected model into existing default-team entries for its model-target names, so the two paths disagree. Impact: the team view shows no model for those members; model resolution still falls back to the agent files (`vibe_teams.resolve_models`), so no functional break was observed. Would confirm: a test asserting the default-team entry model for created standard agents.
- **`_role_agent_names()` and `_selected_model_default()` still treat only `coder` and `reviewer` as standard** (lines 183, 188, 212), so a pre-existing `tester` is not updated by a later model selection and is absent from the `select_model` `updated` payload. Evidence: static reading of `src/vibe/vibe_setup_opencode.py:183-215` and `:1358-1371`. Would confirm: a test that creates a `tester.md` with an old model, runs `select_model` with a new model and asserts the tester's model line changes (currently fails).
- **Broad `except Exception:  # pylint: disable=broad-exception-caught` in `ensure_standard_setup`** (existence check, creation, role assignment, team handling). Kept: the function's contract says errors must not break the setup, and the module already uses this pattern in comparable helpers.
- **CSS `color: var(--nv-primary)` redundancy** in the new anchor rule (the global `a { color: var(--nv-primary); }` rule already exists). Kept: matches the existing `.nv-md a` rule style.
- **Tester prompt text** ("Du schreibst und führst Tests aus, ... und meldest das Ergebnis knapp" is redundantly similar to its description). Kept: mirrors the coder/reviewer wording style.

## Gaps

- Browser suites not run (reported green by the orchestrator; pre-existing failures are recorded in `docs/known-issues.md`).
- The two "left alone" observations above are not covered by tests.

Verdict: PASS
