# Independent Review — GH-290 (ON-2 OpenCode einrichten)

**Reviewed change set:** all 17 modified files from `git diff` plus 5 new untracked files (`src/vibe/vibe_setup_opencode.py`, `tests/unit/test_setup_opencode.py`, `tests/unit/test_setup_opencode_api.py`, `tests/unit/test_key_sync_server_args.py`, `docs/features/GH-290.md`); branch and starting commit `04bc891` taken from the task. `git rev-parse` was blocked by tool permission, so the exact HEAD hash was not independently confirmed; `git status --short` and `git diff` worked and define the inspected scope.

**Summary:** The state machine, consent gate, secret hygiene, S2 credential sync, runner wiring, i18n tables and documentation are implemented thoroughly and are backed by hermetic tests. One material defect remains: the "Run starten" gate in the assistant is still driven only by the old GH-289 harness probe, so it is enabled in state D (no access), contradicting an explicit acceptance criterion. No tests exercise that gate.

**Finding counts:** High 1 · Medium 0 · Minor 2 (non-blocking).

## Acceptance criteria

| # | Criterion | Status | Location & evidence |
|---|---|---|---|
| 1 | State A on missing OpenCode, install or guided handoff; A→D without reload | **PASS** | `src/vibe/vibe_setup_opencode.py:688-703,783-811`; `bin/web/nova-setup.js:776-782`; `tests/unit/test_setup_opencode_api.py:312-335` (+ browser A→D→E→F). Supplied focused run + browser run green. |
| 2 | "Run starten" disabled without access, with a hint | **FAIL — Finding 1** | `bin/web/nova-setup.js:1116-1120`, `src/vibe/vibe_setup.py:201-221`, `src/vibe/vibe_web.py:1951`. No test asserts the button state. |
| 3 | No secret in responses, logs, argv, progress file (placeholder test) | **PASS** | `_redact_secrets`/`_short` (`vibe_setup_opencode.py:107-118`), `_error` → `redact()` (`vibe_web.py:1448-1453`), `_action_add_key` (814-859); `test_setup_opencode.py:717-753`, `test_setup_opencode_api.py:278-297`, `test_keys.py` S2 tests. |
| 4 | Test request never without `consent` | **PASS** | `_require_consent` (773-780) + `_action_test_request` (977-995); UI consent only path `nova-setup.js:761-772,848-855`; tests at `test_setup_opencode.py:526-538` and `test_setup_opencode_api.py:245-252`. |
| 5 | Step visible states "only OpenCode is supported" | **PASS** | Intro/hint `nova-setup.js:881,912,1311/1457`, `hints=['only_opencode']` (`vibe_setup_opencode.py:705`); browser DE/EN test asserts the sentence. |
| 6 | State C hint consistent in assistant, `vibe doctor`, model view | **Documented conflict, not independently testable** | `docs/features/GH-290.md:68-71` and the Trilium note record that F26 was superseded by GH-224; no current adapter emits `assumed` (`grep assumed` shows it only in the new module). The assistant handles `assumed` defensively; no profile fallback was reintroduced. Not treated as a blocker per the task's F26-supersession note. |
| 7 | Key saved in assistant → later run starts without further login (mock integration test) | **PASS (composed evidence)** | `test_setup_opencode_api.py:299-310` (assistant saves to vault), `test_keys.py::TestS2ServerSync` (sync posts credential to mock server, writes auth.json, no secret echoed), `test_key_sync_server_args.py` (runner passes URL/password-file), `test_install_lifecycle.py` (module packaged). A single end-to-end test would strengthen this — minor suggestion below. |
| i18n completeness / layout / API security | **PASS** | `test_setup_i18n.py:107-145,242-277` covers all five variable-based tables in both languages; browser 390×844 DE/EN; routes use standard `_guard`/`_authorized` (`vibe_web.py:1611-1637`); `el()` uses text nodes (`nova-core-base.js:59-88`), so original error text cannot inject markup. |
| S2 sync, docs, manifest, Trilium | **PASS** | `vibe_keys.py` credential POST/DELETE with label filtering and no body echo; `docs/import-manifest.json` entry + checksums; `docs/features/GH-290.md`; Trilium note `NYuVdKaN7sjB` exists, is in German, and describes scope, changes and how-to. |

## Required fixes

### High — "Run starten" is enabled without provider access (AC 2 violated)

- **Location:** `bin/web/nova-setup.js:1116-1120` (`updateRun`), with `src/vibe/vibe_setup.py:201-221` (`_opencode_probe`) and `src/vibe/vibe_web.py:1951` (`_get_setup`).
- **Evidence:** `updateRun()` sets `run.disabled = !ready` where `ready = stepEntry('opencode').state === 'done'`. That step is marked `done` by `_opencode_probe` whenever the harness probe is `ready` or `unknown` — it never checks `opencode auth list` or a selected model. The new state machine correctly reports **D** after installation when no provider is connected (`tests/unit/test_setup_opencode_api.py:312-335`, assert `state == "D"`), but the GH-289 step remains `done`, so the button is enabled and the hint hidden.
- **Consequence:** A user who installs OpenCode but has no credentials can leave the assistant with "Run starten" active, defeating the explicit gating requirement and leading to a run that cannot authenticate.
- **Required correction:** Gate `updateRun()` on OpenCode readiness from `vibe_setup_opencode.state()` (e.g. require `opencode.state` in `("F","C")`) in addition to the GH-289 step state; invoke it whenever `loadOpenCode()`/`openCodePost()` refreshes `opencode` (currently only `renderData()` calls it, before the async load resolves); add a browser assertion that the button is disabled in D/E and enabled in F/C. Apply the same rule to the "Überspringen" path if skipping should not enable a run without access.

## Optional suggestions (non-blocking)

1. **Add one composed integration test (minor).** AC 7 explicitly asks for a mock integration test; current evidence is layered unit tests. A single test that saves a key through `/api/setup/opencode` and then asserts the runner's pre-start `vibe_keys sync` succeeds with the server credential and issues the agent command would make the criterion self-contained.
2. **Revisit the state-C wording (minor).** The implemented C text "Vibe nutzt das nächstpassende Profil." is the literal ticket text, but GH-224 removed version profiles, so the sentence describes behavior that no longer exists. Consider a wording that reflects the version-free adapter while keeping the "newer version" warning; the conflict is already documented in `docs/features/GH-290.md:68-71`.

## Verification limits

- Check results are **coordinator-supplied**, not re-run by the reviewer: focused 324 OK, browser 16 OK, `verify.sh package` exit 0, `verify.sh full` exit 0 / BASELINE-OK (3614 tests, 8 documented baseline failures), import-manifest check OK (116 files). The reviewer inspected code and assertions only.
- The last "narrow setup-state polish" after the `full` run is covered only by the supplied focused run; the reviewer did not execute it.
- The exact HEAD hash could not be confirmed (`git rev-parse` permission denied); scope is the working-tree diff plus untracked files as listed above.

Verdict: CHANGES REQUIRED
