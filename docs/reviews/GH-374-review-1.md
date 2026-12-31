# Review GH-374 — round 1

**Work package:** GH-374 "Auth-Fehler im Lauf: klare Meldung, keine Retries, konsistenter Status"
**Worktree:** `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-374-0pn9wwmg` (branch `feature/m0p/gh-374`, base `469b114`)
**Reviewer:** read-only; no file was changed.

**Method note (verification limit):** this review session provides no shell/terminal tool, so I could not re-run `python3 -m unittest`, `ruff`, `node --check`, or `scripts/check-import-manifest.py`. I reviewed the worktree statically, file by file, against the package baseline copy (`.../vibe-GH-374-0pn9wwmg-baseline`, the start state), and re-derived the changed regions from the code itself. The gate and test results quoted below are the tester's supplied evidence, not reproduced by me; I mark where I could and could not corroborate them.

---

## Findings (severity-ordered)

### F1 — Medium: the model display is still empty when no team/override supplies a model

The ticket's Soll says "Die Modellanzeige ist gefüllt", and `docs/features/GH-374.md:28-34` claims the model is shown "instead of `–`". The delivered chain starts from `run_agent_selection()`, which can legitimately return an empty string while the harness runs with the agent's configured model:

- `src/vibe/vibe_agents.py:1047-1082` — without `teams.json`, the function returns only `config["modelle"].get(agent, "")`. The agent's own model (the global agent file's `model:`) is not consulted. In the team branch the Vibe agent model *is* passed as a fallback (`vibe_agents.py:1068-1072`), which shows the agent default is part of the intended resolution there.
- `tests/unit/test_project_agents.py:427-432` and `tests/unit/test_agent_management.py:1532-1539` explicitly pin the empty return (`run_agent_selection(...) == ""`) for a configured agent without an override / for `vibe-agent`.
- `src/vibe/vibe_cli.py:744,751-762` — that value is the only model written to the run registry and passed to the runner.
- `src/vibe/vibe_runner.py:1725-1729` resets `state.model = config.base_model`; `:1730-1734` returns early when no team-per-work-package is active (so no re-resolution); `:1794-1796` resolves a model only in the team branch; `:1800-1823` then writes `state.model` via `set-model` (an empty value removes the field).
- `src/vibe/vibe_web.py:2060-2064` returns `model` only when the registry record has it; `bin/web/nova-output.js:619,440` falls back to `–`.
- The run nevertheless has a model at runtime: the runner's merged opencode configuration resolves agent models (`src/vibe/vibe_runner.py:2486-2612`), and `tests/unit/test_agent_management.py:4255-4256` reads an effective model from that merged config.
- `SPEC.md:124` documents the resolution order as "team on the work package > project team > default team > agent default model" — the last step is not reflected in the registry.

The browser test for the model row injects the model directly into the registry (`tests/browser/test_output_ui.py:1688-1713`), so the first link (agent model → registry) has no test at all. In the supported configuration "no teams file + no per-agent override" (a fresh project, as this worktree itself has no `.vibe/agents.json`), the reported `Model: –` symptom would persist even though the agent runs with its configured model.

Suggested fix: resolve the agent default model for the registry (e.g., in `_apply_package_team` from the merged configuration or from `vibe_agent_status()`), or explicitly document the limitation and add a test exercising the real resolution.

### F2 — Minor: `/api/subagents` loses the F10 "live tmux, no registry record" case

`src/vibe/vibe_web.py:2038-2043` computes the effective state only when a registry record exists; without a record it stays `""`, so `:2059` reports `running: false` and `:2069-2070` omits `agent`. In the same situation `_get_run_state` (`vibe_web.py:1943-1962` via `vibe_tmux.run_state`) reports `running: true`, and `run_is_active()` (`vibe_web.py:689-705`) is explicitly documented to fall back to the tmux session (`vibe_tmux.py:240-248`: no record + live session ⇒ `running`). So `/api/run-state` and `/api/subagents` disagree for the same run, and the output view removes its cards (`bin/web/nova-output.js:617`). No test covers this case (the existing subagent tests register a record without a session and rely on the `None` rule). Low real-world frequency (registry deleted/rotated), but it is an internal contradiction introduced by the change. A probe of `sess(name)` when no record exists would close it, or the behaviour should be documented.

### F3 — Minor: the resume/session list still labels an orphaned run "läuft"

`vibe_runs.session_overview` maps the raw registry state through `SESSION_STATES` without the effective-state rule (`src/vibe/vibe_runs.py:1884-1898`). The output view shows the resume box exactly when the effective run state is no longer running (`bin/web/nova-output.js:679`), and prints that label next to the resume button (`:715`); the sessions panel does the same (`bin/web/nova-project.js:428`). For an orphaned run the main pill says "abgebrochen" while the session row says "läuft", and clicking resume is then refused by `run_is_active` (`src/vibe/vibe_web.py:3352`, `src/vibe/vibe_cli_sessions.py:221-233`). This follows from the binding decision to keep gating register-authoritative, so I do not treat it as a blocker, but the *label* is a display-only value and could use the effective state without touching gating.

### F4 — Nit: `effective_run_state` docstring overstates equivalence

`src/vibe/vibe_runs.py:87-88` says "Dieselbe Regel wie in `vibe_tmux.run_state`", but for a missing record `run_state` returns `idle` (`vibe_tmux.py:247-248`) while `effective_run_state(None, False)` returns `ended` (asserted in `tests/unit/test_error_keys_backend.py:285-287`). Production callers only pass registry states, so this is documentation precision only.

### F5 — Nit: `vibe_runs` module header does not list the new CLI surface

`src/vibe/vibe_runs.py:27-36` lists `key`, `start`, `finish`, `rotate` but not `set-model` (defined at `:2022-2025`), and the `start` synopsis omits `[--model M]`.

### F6 — Evidence notes (not defects)

- Browser suites (`test_glossary_errors_ui`, `test_output_ui`) were last run before the final display-only change (`docs/features/GH-374.md:81-83`). The final change touches pill labels and `/api/subagents` `running` semantics, which those suites exercise. The browser fixtures I read register runs without a session (`tests/browser/test_output_ui.py:1489-1503`), so the `None` rule keeps them "running" and the risk is low, but a browser re-run after the final change is not in the recorded evidence.
- `docs/import-manifest.json`: all 12 program files are present in `files[]`, and their `bytes` values differ from the baseline manifest in a way consistent with the edits I observed (e.g. `vibe_runs.py` 87621→89883, `vibe_web.py` 193573→195924, `nova-output.js` 42772→43251). I could not recompute the SHA-256 values in this session; the tester's `quick` gate (137 files OK) is the covering evidence.
- `TICKET-GH-374.json` is runtime state; I could not run `git status` to confirm the working tree, but nothing unexpected appears in the worktree.

---

## Verified correct

**AC1 — exactly one attempt on auth**
- `src/vibe/vibe_packages.py:155-165` adds `reconnect\s+opencode\s+console`, `invalid token`, `login required` to `AUTH_PATTERNS`; `classify_output` (`:1416-1430`) lowercases the text and checks auth before network, so `[Fehler] Reconnect OpenCode Console to continue.` is `auth` in any case with or without prefix.
- A bare "reconnect" does not match; `tests/unit/test_package_gates.py:204-235` pins both the positive wordings and the negative protection (`Please reconnect and retry` → `other`, `Reconnecting failed: connection reset by peer` → `network`).
- `src/vibe/vibe_runner.py:4557-4572` breaks the attempt loop for class `auth` (no `Wiederhole …` line, `_block_package` sets `summary.stop = 1`, `vibe_runner.py:2861-2866`), and `_package_run_attempts` (`:4022-4071`) exits the `while` on that break. `tests/unit/test_error_keys_backend.py:544-579` proves it with the real `classify` subprocess, six allowed tries and a `Wiederhole`-free log.
- The retry path for non-auth classes is unchanged and still covered (`test_retryable_failure_leaves_no_error_class_on_the_summary`, `:515-542`).

**AC2 — cause and action in DE and EN**
- `bin/web/nova-errors.js:16-21` now gives the auth card the cause ("Der Anbieter-Schlüssel ist ungültig oder abgelaufen."), the exact action "Anbieter-Schlüssel prüfen/erneuern", target `#/setup/opencode`, and a matching hint; the old wording is fully removed (no remaining occurrences in `bin/web`). EN translations are at `:277-282`, DE identities at `:316-321`.
- The action button really navigates to the target (`nova-errors.js:202-230`).
- Pinned by `tests/unit/test_error_i18n.py:206-226,304-321` and the browser test `tests/browser/test_glossary_errors_ui.py:646-686` (DE exact action, EN provider-key wording, original message preserved).

**AC3 — consistent status (main surfaces)**
- `vibe_runs.effective_run_state` (`src/vibe/vibe_runs.py:80-96`) is one rule: live session ⇒ `running`, dead session ⇒ `ended`, unverifiable/absent name ⇒ registry state stays.
- Applied without rewriting the registry in `vibe runs list` (`src/vibe/vibe_cli.py:936-953`), `GET /api/runs` (`src/vibe/vibe_web.py:1331-1346`), `GET /api/run-state` (`:1943-1962`), `GET /api/subagents` (`:2027-2073`) and the ticket result card (`src/vibe/vibe_services.py:388-395`).
- The `running` flag, the subagent gate and the `agent` projection of `/api/run-state` and `/api/subagents` follow the effective state; `run_is_active()` and its gating consumers are unchanged (`vibe_web.py:611,689-705,837,909,2019,3352`). The boundary described in the binding scope decision is therefore actually kept.
- `_get_sessions` `running` is deliberately unchanged: `tests/unit/test_sessions_api.py:452-467` explicitly requires registry semantics ("Ein laufender Registereintrag muss running wahr machen"), and its JS consumers (`nvpSessionsBusy`: `bin/web/nova-project.js:316,534`, `bin/web/nova-project-list.js:321`) are resume-button gating only. Claim verified.
- The pill label table is shared: `bin/web/nova-evals.js:16-23` exports `NV_EVAL_STATE_LABELS`; output view (`nova-output.js:425-431,499-503`), hero poll (`nova-project-core.js:302-309`), hero (`nova-project.js:287-295`) and home card (`nova-home.js:125-133`) all use it; the labels match `SESSION_STATES` (`vibe_runs.py:116-125`). The new static test `tests/unit/test_run_state_display.py` checks the table, its use by every pill file, and EN coverage for every label.
- Model chain where a model is resolved: registry `start(model=)`/`set_model` (`vibe_runs.py:1196-1267`, CLI `:2016-2025,2152-2175`), runner `register_start --model` and `set-model` before the agent start (`vibe_runner.py:1070-1112,1800-1837`), `/api/subagents` (`vibe_web.py:2060-2664`), summary row (`nova-output.js:440`). The registry write is fail-open: `_register_model` catches `OSError`/`SubprocessError`/`ValueError` and `_run_logged` never raises on a non-zero exit (`vibe_runner.py:521-531,1800-1823`); `tests/unit/test_runner_package_phases.py:2171-2299` covers start/register/set-model order and the failing-write case.

**Tests**
- New/changed tests are feature-oriented and derive from the ticket: classification matrix and negative protection, one-attempt auth break, auth card DE/EN, effective-state matrix and API contracts for orphaned runs, `/api/runs`, `result_info`, `vibe runs list`, shared pill table, model chain.
- The seven fixture-driven cases only changed their precondition: `start_active_run` now creates a real tmux session on its own socket in the isolated `TMUX_TMPDIR` and sets `VIBE_MANAGED` (`tests/unit/test_output_view_api.py:414-483`, `tests/unit/test_harness.py:2576-2644`), and teardown uses `tmux -L <session> kill-server`. I compared the surrounding test bodies against the baseline: they are unchanged (identical text at `test_output_view_api.py:520-559,590-619,680-744` and the harness helpers); no expectation was weakened. The docstring "Registereintrag plus offene tmux-Sitzung" now matches the fixture, which it did not before.
- The new tests in `test_package_gates.py`, `test_web_routes.py`, `test_run_control.py`, `test_error_i18n.py`, `test_runner_package_phases.py`, `test_error_keys_backend.py` and `test_run_state_display.py` extend the existing classes rather than duplicating them.

**Docs and manifest**
- `docs/features/GH-374.md` exists, is in English, proportional, and records outcome, changes, boundaries and verification.
- Living docs updated: `docs/features/README.md:137`, `docs/features/current/runner.md:64-72`, `docs/features/current/runs-output.md:17-30,91-95,134-135`.
- `docs/import-manifest.json` has the GH-374 entry (`:4-36`) listing exactly the 28 expected files (12 program + 11 tests incl. the new one + 5 docs incl. the manifest itself), dated 2026-12-20, with a substantive reason.

**Scope discipline**
- No gate/baseline files (`scripts/verify.sh`, `tests/verify-baseline.json`), no new dependencies, no secrets in the changed files. The changes are confined to the ticket's surfaces; no unrelated refactor is visible.

---

Verdict: CHANGES REQUIRED
