# Review GH-374 — round 2

**Work package:** GH-374 "Auth-Fehler im Lauf: klare Meldung, keine Retries, konsistenter Status"
**Worktree:** `/home/nutzer/vibe-workspace/_logs/worktrees/vibe-GH-374-0pn9wwmg` (branch `feature/m0p/gh-374`, base `469b114`)
**Reviewer:** read-only; no file was changed and no test was executed by me (see verification limits).

**Summary.** Round 1 raised one Medium (F1), two Minor (F2, F3), two Nits (F4, F5), and an evidence note (F6). I verified each claimed resolution directly against the final code, re-derived the F1 model chain end-to-end, checked that no existing expectation was weakened, and reviewed the two `I001` fixes, the docs, and the manifest entry. All round-1 findings are resolved; no new defect was found.

Finding counts: Critical 0 · High 0 · Medium 0 · Minor 0 (optional suggestions: 0).

---

## Findings (severity-ordered)

**No required fixes.** No Critical, High, Medium, or Minor finding remains.

---

## Acceptance criteria — status and evidence

### AC1 — exactly one attempt on an auth error: PASS
- `src/vibe/vibe_packages.py:155-165` adds `reconnect\s+opencode\s+console\b`, `\binvalid[_\s-]+token\b`, `\blogin required\b` to `AUTH_PATTERNS`; a bare "reconnect" is not matched.
- `src/vibe/vibe_runner.py:4557-4572` breaks the attempt loop on class `auth` with the fixed block reason and no `Wiederhole …` line; `_block_package` sets `summary.stop`/`blocked`.
- Verification evidence (supplied, not reproduced by me): `tests/unit/test_error_keys_backend.py` one-attempt test with the real `classify` subprocess (6 allowed tries, `Wiederhole`-free log); `tests/unit/test_package_gates.py` positive wording + negative protection matrix. Unit split reported 156 OK.

### AC2 — message names cause and action: PASS
- `bin/web/nova-errors.js:16-21`: cause "Der Anbieter-Schlüssel ist ungültig oder abgelaufen.", exact action "Anbieter-Schlüssel prüfen/erneuern", target `#/setup/opencode`, matching hint; EN at `:277-282`, DE identities at `:316-321`.
- Verification evidence (supplied): `tests/unit/test_error_i18n.py`, browser `tests/browser/test_glossary_errors_ui.py` (final run 17 OK).

### AC3 — UI and `vibe runs` show the same status: PASS
- Single rule `effective_run_state` (`src/vibe/vibe_runs.py:82-100`) applied in `vibe runs list`, `/api/runs`, `/api/run-state` (`vibe_web.py:1943-1962`), `/api/subagents` (`vibe_web.py:2027-2077`), result card.
- Shared pill table `NV_EVAL_STATE_LABELS` in `bin/web/nova-evals.js`, consumed by output/hero/home; pinned by new static `tests/unit/test_run_state_display.py` (read: substantive, checks table, all four pill files, EN coverage, no binary läuft/gestoppt fallback).
- F2 no-record case (`vibe_web.py:2044-2047`): `live = bool(vibe.run_state(n).get("running"))` — I confirmed `vibe_tmux.run_state` (`vibe_tmux.py:240-252`) returns `state="running", running=True` for no record + live session, so `/api/run-state` and `/api/subagents` agree; `agent` stays guarded by `live and record`, no invented field. Test at `tests/unit/test_output_view_api.py:517-587` asserts both endpoints' `running` match.
- F3 separation (`vibe_runs.py:1898-1919`): raw `state`/`state_label` unchanged; `effective_state`/`effective_state_label` added; display consumers `nova-output.js:715-716`, `nova-project.js:428-429`, `vibe_cli_sessions.py:88-100` use the effective label with `or state_label` fallback. `--aborted` (`vibe_cli_sessions.py:205-207`) still filters raw `state == "aborted"`, so an orphaned running run is not resumed. Three F3 tests read and well-formed (`test_sessions_cli.py:302-322,667-687`; `test_sessions_registry.py:403-433`).

### Soll — model display filled: PASS
- End-to-end chain verified: `run_agent_default_model` (`vibe_agents.py:1085-1089` → `_global_agent_map()` model at `:475`) → `cmd_run` fallback (`vibe_cli.py:746`) → registry `start(model=)` (`:753-764`, `vibe_runs.py:1213,1240-1242`) → runner argv (`:811`) → `config.base_model` (`vibe_runner.py:3409`) → `register_start --model` (`:1092-1094`) and `_register_model`/`set-model` (`:1800-1837`, `vibe_runs.py:1249-1271`) → `/api/subagents` `model` (`vibe_web.py:2066-2068`) → summary row `setTx(row.model, mainModel || '–')` (`nova-output.js:440,619`).
- **Fails closed** for unknown agents: `_global_agent_map().get(agent)` → `{}` → `""`; `run_agent_selection` also raises `ValueError` for a deselected/unknown agent before the fallback is reached. No invented model. Pinned `""` contract (`test_project_agents.py:427-432`) left intact; new test `test_cmd_run_registers_the_agent_default_model_without_team_or_override` (`:498-539`) asserts both registry and runner argv carry `opencode/global-modell`.

---

## Verified correct (additional)

- **Round-1 resolutions hold in code:** F1, F2, F3 all present as described; F4 docstring (`vibe_runs.py:82-93`) now explicitly states it does not model `run_state`'s `idle` abbreviation; F5 header (`vibe_runs.py:30-35`) lists `[--model M]` and `set-model`.
- **Orchestrator decision on `effective_state` vocabulary:** `SESSION_STATES["ended"] = ("aborted", "abgebrochen")` (`vibe_runs.py:128`) — the same mapping the raw field already uses for a registry `ended` run, so the session list keeps one vocabulary and the rendered label is identical (`abgebrochen`). Consistent, not a new inconsistency.
- **Fixture:** `FAKE_TMUX_LIVE` (`test_sessions_cli.py:40-67`) is the established recording-tmux shim (reports `has-session` only for named live sessions); "active run" tests pass it explicitly (`:280`, `:700`) while orphan tests omit it. No expectation was weakened.
- **I001 fixes:** `vibe_results.py:27` `vibe_sandbox, vibe_storage` (was storage,sandbox) and `vibe_setup_vibe_agent.py:21` `vibe_agent_rules, vibe_agents` (was agents,rules) — import order only, verified against the baseline copy; no behavior change.
- **Docs:** `docs/features/GH-374.md` records outcome, changes, boundaries, and verification with the final numbers; living docs updated (`current/runner.md:61-67,167`, `current/runs-output.md:17-35,96-100,139-142`, `README.md:137`).
- **Manifest:** GH-374 entry lists exactly 35 files (6 JS + 10 Python program, 14 tests, 5 docs); `files[]` contains refreshed `bytes`/`sha256` entries — e.g. `nova-output.js` 43327 bytes (`:3477-3480`), differing from the round-1 value 43251, consistent with the later display edit.
- **Scope discipline:** `TICKET-GH-374.json` is unmodified runtime state (`state=in-progress`, empty `commit`/`test`). No gate/baseline file appears in the change set; no new dependency or secret observed in the changed files; the extra `I001` fixes are the only unrelated edits and are explicitly recorded in the manifest/docs as permitted by the project rule.

---

## Verification limits

- The `shell` tool was denied ("Permission denied: shell") on every attempt, and no shell is exposed in the Code Mode catalog. I therefore **could not** re-run `python3 -m unittest`, `ruff check`, `py_compile`, `node --check`, `python3 scripts/check-import-manifest.py`, or `git status`/`git diff` — the same static-only limitation as round 1, despite the intent to reproduce them.
- Consequently I did not recompute SHA-256 values; manifest-hash correctness rests on the supplied evidence (`check-import-manifest.py` OK; gate "137 Dateien stimmen … überein", Exit 0). All quoted test/gate/browser numbers are the tester's supplied evidence, not reproduced by me.
- The change set was established statically from the supplied scope description, the manifest entry, and direct reads of every key file versus the baseline copy (`...-baseline`); I found no contradiction. No new or untracked file was found beyond the three listed in the scope description.

Verdict: PASS
