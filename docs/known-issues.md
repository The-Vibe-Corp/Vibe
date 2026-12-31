# Known issues

Unresolved findings that are visible but not fixed in this repository state. A
listed issue does not waive a failing gate; the verification baseline records
an accepted signature only for the named environment.

## Pre-existing pylint findings outside the exception list

- **Observation:** `tests.unit.test_code_quality` reports 34 pylint findings
  outside the exception list of `tests/unit/test_code_quality.py` in untouched
  `bin/` modules (`vibe-web.py`, `vibe_github.py`, `vibe_packages.py`,
  `vibe_runs.py`, `vibe_sandbox.py`, `vibe_storage.py`). Categories include
  `implicit-str-concat`, `possibly-used-before-assignment`,
  `redefined-builtin`, `duplicate-code`, `too-few-public-methods` and
  `global-statement`. The linted set does not include `bin/vibe_runner.py`.
  The finding set is unchanged at package start commit `14c3df6`; only one
  allowed `too-many-branches` was added by GH-175 in `bin/vibe_sandbox.py`, and
  GH-174 did not touch those modules. The signature is
  `sha256:eac96ab3fec76c60ac6ae803f9a4a1f3ceac1899a2070b64d11097ad64ca8255`
  (class `AssertionError`).
- **Impact:** The `full` gate for environment `pi-aarch64-py3.14-namespaces`
  is only green with `BASELINE-OK`; real regressions in those modules are still
  detected because the comparison is signature-based.
- **Evidence:** The same failure message and signature
  `sha256:eac96ab3fec76c60ac6ae803f9a4a1f3ceac1899a2070b64d11097ad64ca8255`
  reproduce on the untouched start-state copy of `14c3df6` and on the current
  worktree. The signature was added to `tests/verify-baseline.json` under that
  environment, following `docs/verification-baselines.md` (module and
  comparison evidence also in `docs/features/GH-175.md`).
- **Next step:** Fix the findings module by module and remove the baseline
  entry once `tests.unit.test_code_quality` passes.

## Finish guide test fails intermittently in full browser-file runs

- **Observation:** The browser test
  `test_project_guide_save_writes_spec_and_stays_on_finish`
  (`tests/browser/test_setup_on4_ui.py:1111`) fails intermittently when its
  suite runs, reporting an empty `Umgebung` section in `SPEC.md` after the
  guide save. The test and the guide-save code were not touched by GH-378.
- **Impact:** A run of `tests/browser/test_setup_on4_ui.py` can show one
  failure that is not a regression; the `quick` gate stays green and the
  GH-378 finish-folder cases pass.
- **Evidence:** During GH-378 the failure appeared once in a class-scope run
  and once in a full-file run, and never on immediate isolated repeat
  (`python3 -m unittest
  tests.browser.test_setup_on4_ui.FinishProjectOptionUITest`); the other
  runs of the same suites were OK. Start state `469b114` contains the same
  test without GH-378 changes.
- **Next step:** Reproduce under load and fix the timing/ordering between the
  guide save and the `SPEC.md` read; remove this entry once the suite is
  stable.

## Load-dependent unit flakes in the parallel full run

- **Observation:** `tests.unit.test_pause_after_package` still fails
  intermittently only under the parallel `full` load, not in focused runs
  (`OSError`,
  `sha256:ecf2a3481b626b9600d869237afa2fe2dcc4c4a3acfb8eaf1e73e6e3817dcc2f`,
  `[Errno 39] Directory not empty` while removing a `TemporaryDirectory`).
  The former GH-305 pagination flake
  (`SubagentLivenessProjectionTest.test_child_on_second_session_page_is_found`)
  is resolved: the synthetic child now starts after the run start, so the
  run filter cannot drop it at a second boundary (GH-340).
- **Impact:** The `full` gate for the package worktree can still report exit 7
  when no changed module fails. The remaining signature is not in
  `tests/verify-baseline.json`.
- **Evidence:** `test_pause_after_package`: 16 of 16 twice in isolation and in
  four concurrent copies; observed in GH-341, and the ENOTEMPTY class was
  observed there for `test_ticket_feedback_processing`. The pagination case
  passed 22 fresh processes and a complete `full` run after the GH-340 fix.
  See `docs/features/GH-341.md` and `docs/features/GH-340.md`.
- **Next step:** Make the remaining case deterministic or isolate its
  temporary directory; do not add a baseline entry for a flaky unit test.

## Load-dependent timeout in `tests.unit.test_setup`

- **Observation:** In the GH-510 `full` run (parallel load),
  `SetupApiTest.test_get_setup_returns_no_project_guide_by_default` failed
  with `TimeoutError: timed out` in `http.client`, giving module signature
  `sha256:0d74a32dd3fb24b0f60ccfd5d10ef12ab08819a158e7bf1984515785701f3fc8`.
  The module is not in `tests/verify-baseline.json` for `head_of_vibe`, so
  `full` exited 7 with it as a new regression.
- **Impact:** The `full` gate can report this module as a new regression even
  though no package change touches it; the GH-510 module
  `tests.unit.test_setup_systemcheck` was green in the same run.
- **Evidence:** The single test passes in isolation on both the GH-510
  worktree (1 test OK, 2.954 s) and the unchanged scratch baseline copy
  (1 test OK, 3.007 s); no package change touches that module, so this is
  consistent with a pre-existing load-dependent flake.
- **Next step:** Make the setup HTTP fixture wait robust under parallel load
  or raise its timeout; do not add a baseline entry for a flaky unit test.

## Pre-existing failure in `tests.unit.test_settings`

- **Observation:** `PrepareRuntimeOwnerTest.test_dead_owner_is_taken_over`
  fails in focused runs (`AssertionError: '10c2987796037d26' ==
  '10c2987796037d26'`) on both the worktree and the unchanged scratch
  baseline. Under the parallel `full` load,
  `test_live_owner_blocks_binding_and_preserves_instance_and_token`
  additionally fails while removing a `TemporaryDirectory`
  (`OSError`, `sha256:3fffc226676274afa5eb34ac5d1d6835cc9da4a16e7cd0ba13ee9e91485c1b08`,
  `[Errno 39] Directory not empty`).
- **Impact:** `tests.unit.test_settings` is not green in `full`; the module
  is not in `tests/verify-baseline.json` for `head_of_vibe`, so `full` exits 7
  with this module as a new signature even when no changed module fails.
- **Evidence:** Observed in GH-491 on the worktree (`files 4728, 9 modules
  failed`) and reproduced identically in
  `python3 -m unittest tests.unit.test_settings` in the untouched baseline
  copy; the ENOTEMPTY class is already documented above.
- **Next step:** Make the dead-owner handover and temporary-directory cleanup
  deterministic; do not add a baseline entry for a flaky unit test.

## Pre-existing failure in `tests.unit.test_lifecycle`

- **Observation:** `tests.unit.test_lifecycle` fails in focused runs and under
  the parallel `full` load with `AssertionError: ... Dashboard läuft bereits
  ...` after `vibe ui stop` (e.g.
  `DashboardOwnerTest.test_owner_is_taken_over_after_ui_stop`), plus
  `test_stale_owner_is_taken_over_after_crash` and
  `test_ui_start_marks_the_session`. The module is not in
  `tests/verify-baseline.json` for `head_of_vibe`, so `full` reports it as a
  new regression even though no package change touches lifecycle code.
- **Impact:** The `full` gate exits 7 with `tests.unit.test_lifecycle` as an
  unaccepted signature although the package changes do not cause it.
- **Evidence:** The same focused failure reproduces on the unchanged scratch
  baseline copy next to the GH-499 worktree
  (`DashboardOwnerTest.test_owner_is_taken_over_after_ui_stop`). The GH-512
  `full` run additionally hit
  `ManagedProcessTest.test_every_combination_of_running_processes` (target
  `ui`) with `AssertionError: ... Sitzung vibe-ui nach dem Beenden nicht
  prüfbar` (signature `sha256:72e40581…`); `python3 -m unittest
  tests.unit.test_lifecycle` on the worktree and on the unchanged baseline
  copy both failed with the same 4 failures.
- **Next step:** Determine why the stopped dashboard owner PID is still
  visible to `prepare_runtime` or why the session-marker test sees no tmux
  call in this environment; do not add a baseline entry for the flaky module.

## Load-dependent signature of baseline-known `tests.unit.test_bazzite_starter`

- **Update (GH-514):** the host-`xdg-open` failure (`sha256:01feccf6...`) is
  fixed and its baseline entry removed; the module passed in the GH-514
  `full` run. The `RealDashboardTest` parallel-load instability below remains
  open as a separate concern.
- **Observation:** Alone, `tests.unit.test_bazzite_starter` fails with the
  recorded baseline signature for `vibe_starter_v017.StarterError: xdg-open
  wurde nicht gefunden` (`sha256:01feccf6...`). Under the parallel `full`
  load, `RealDashboardTest` can additionally fail with `Dashboard konnte nicht
  beendet werden: Exit-Code 1`, which becomes the first error and changes the
  module signature.
- **Impact:** `full` reports an unaccepted signature for a module already known
  in the baseline even though no package change affects it.
- **Evidence:** GH-499 `full` run: 7 errors in the module and signature
  `sha256:5160d998...`; the module alone yields 6 errors and the baseline
  signature, reproduced identically on the unchanged scratch baseline copy.
- **Next step:** Make `RealDashboardTest` deterministic under parallel load;
  do not add a baseline entry for the load-dependent signature.

## Real-sandbox acceptance tests skip in nested environments

- **Observation:** The acceptance tests for the read-only project sandbox
  (GH-202) need bubblewrap to create a user namespace. When the tests already
  run inside a sandbox, bwrap cannot create a nested namespace and those cases
  skip with a reason. EROFS, commit, and hook behavior is therefore not
  exercised in that run.
- **Impact:** A nested run cannot prove the mount-level guarantees; the
  assertions are only verified on a non-nested host.
- **Evidence:** The real-sandbox cases report `skipped` when
  `VIBE_SANDBOX_ACTIVE` is set or bwrap's namespace probe fails; see
  `docs/features/GH-202.md`.
- **Next step:** Run the real-sandbox acceptance cases on a host that allows
  unprivileged user namespaces.

## Bind-level read-only is not inode-level

- **Observation:** A read-only bind mount blocks creating or renaming entries
  in the mounted directory, but not writing through an existing hardlink. An
  agent that can hardlink a file from a read-only path `P` into the writable
  worktree can modify that inode through the hardlink.
- **Impact:** This is a pre-existing, systemic property of the bind-mount
  approach, not specific to GH-202. The mount-level acceptance (no direct
  writes to `P`) still holds; protection against hardlink aliasing would need
  a different isolation mechanism.
- **Evidence:** Bind mounts constrain directory mutations, not inode contents
  reached by another name; GH-202 binds `P` read-only and keeps only the
  worktree writable.
- **Next step:** Treat as a known boundary of the sandbox; revisit only if a
  stronger isolation model is adopted.

## Full gate has no baseline section for this nested environment

- **Observation:** `bash scripts/verify.sh full` cannot produce a green or
  `BASELINE-OK` result in this worktree. Without flags it exits 6 because the
  read-only `.vibe/project.env` has no `VERIFY_TESTS`; GH-397 now reports the
  missing `VERIFY_TESTS` in the UI and preflight, while this package worktree's
  runner-owned `.vibe/project.env` still lacks it, so the unconfigured full
  gate remains exit 6 here. With the engine's documented `--tests tests/unit
  --tests tests/browser` it runs 4681 tests and exits 7 because the environment
  label matches no section of `tests/verify-baseline.json`, so every failed
  module is counted as a new regression
  (`VERIFY_RESULT: mode=full tests=4681 failed_modules=8`).
- **Impact:** The full gate cannot distinguish known environmental failures
  from package regressions here. A package-caused failure found by that run
  (`tests.unit.test_runner_config_layers`, the 60-line cap on `_load_settings`)
  was fixed and rechecked; the remaining failures are browser/playwright and
  `xdg-open` cases that also fail on the untouched start-state copy and are
  unrelated to GH-355. Direct browser runs on that copy additionally time out.
  No baseline was changed and no check was weakened.
- **Evidence:** GH-355 focused runs are green; `verify.sh quick` and
  `verify.sh package` exit 0. At the unchanged baseline, `tests.unit.test_bazzite_starter`
  fails with the same `StarterError` (`xdg-open wurde nicht gefunden`) and
  `tests.browser.test_activity_ui` fails with assertion errors; a combined
  direct run of five further browser modules exceeded the time budget.
  GH-376 adds further evidence: on its final state `tests.browser.test_setup_on4_ui`
  is green (26 tests) while `tests.browser.test_setup_ui` (10 failures, 1 error)
  and `tests.browser.test_project_ui` (14 failures, 5 errors) fail with
  signatures reproduced unchanged on the untouched start-state copy, and one
  of them passes in isolation on both copies. GH-420 adds further evidence:
  on this package's worktree `tests.browser.test_setup_ui` fails with 10
  failures and 2 errors (the pre-colour-case run, 57 tests), and a focused
  `ProviderCatalogUITest` run reproduces the same two guide-poll failures
  (`Der Anleitungs-Poll baute das OpenCode-Panel neu auf`) on the untouched
  package baseline copy, while the GH-420 classes stay green
  (`ProviderModelCheckUITest`, 8 tests, and `KeyCheckAfterSaveUITest`,
  4 tests).
- **Next step:** Provide a baseline section for this environment through the
  reviewed bootstrap process, or make the browser/xdg-open suites deterministic
  in nested sandboxes. A listed issue does not waive the failing full gate.
- **Update (GH-514):** `tests.unit.test_bazzite_starter` is now independent of
  the host's `xdg-open` and its baseline entry was removed. In this worktree
  the project configuration provides `VERIFY_ENV=head_of_vibe` and
  `VERIFY_TESTS=tests/unit`, so `bash scripts/verify.sh full` exits 0 as
  `BASELINE-OK` with the remaining baseline-known modules.

## GH-369 fresh doctor check: residual review findings

- **Observation:** The GH-369 review (round 2, `docs/reviews/GH-369-review-2.md`)
  recorded three residual, non-blocking findings: (a) if `doctor_entries()`
  itself raises, `doctor_fresh()` falls back to `{"entries": [], "fresh": false}`
  and both `GET /api/doctor` and the setup probe render that empty result as
  success (`restart_required: false`, step `done`) instead of an error/waiting
  state; (b) `_stop_process_group()` uses `os.killpg`/`SIGKILL` without a
  non-POSIX guard, so a child could leak on a platform without `killpg`
  (`doctor_fresh` catches the exception); (c) the distrobox path of the child
  `vibe doctor` is untested — all subprocess tests set `VIBE_NO_CONTAINER=1`,
  so the 20-second `DOCTOR_FRESH_TIMEOUT` is unproven on a cold container.
  In addition, no test asserts that the 5-second guide poll no longer triggers
  a doctor evaluation (review finding 6).
- **Impact:** All four are edge paths for GH-369. An empty doctor result can
  only occur if `doctor_entries()` fails wholesale (previously such an
  exception became an error step); the non-POSIX leak is outside the
  bash-only contract of the feature; a distrobox host whose cold start exceeds
  20 seconds would show the restart hint although a restart does not help.
- **Evidence:** `docs/reviews/GH-369-review-2.md`, findings 2, 4, 5 and 6;
  code locations `src/vibe/vibe_cli.py` (`doctor_fresh` fallback),
  `src/vibe/vibe_opencode.py` (`_stop_process_group`),
  `tests/unit/test_setup_systemcheck.py` (`VIBE_NO_CONTAINER=1`).
- **Next step:** Treat an empty doctor array as an error/waiting state, guard
  the process-group kill for non-POSIX hosts, and add a distrobox-budget test
  or an explicit documented bound; add a poll-decoupling test if the guide
  poll is next touched.

## GH-373 key check: residual review findings

- **Observation:** The GH-373 review (`docs/reviews/GH-373-review-1.md`)
  recorded five residual, non-blocking findings. GH-419 addressed the
  legacy-registration parts: a selected vault key is now registered in the
  installed OpenCode credential store, `check_key` syncs it before selecting a
  probe model and no longer resets afterwards, so the legacy `auth.json`-only
  write is resolved and finding (c) is addressed at the mechanism level: the
  real-key path is exercised through the store import, but a real paid
  provider call is still not run in tests, so the path stays unproven against
  a live provider; see [GH-419](features/GH-419.md). Still open: (a) the
  "exactly once" guard lives per browser tab
  (`bin/web/nova-setup.js`), while `check_key` runs `sync → model probe`
  without synchronisation on shared state, so two tabs can overlap and
  produce a false `rejected` or let a later record overwrite a newer
  `pending`; the single-tab flow is protected. (b) A sync that wrote the
  legacy `auth.json` entry or replaced store credentials and then failed
  returns `unchecked` without cleanup; a pre-existing provider entry in
  `auth.json` removed by a reset is not restored, and `sync_reset` ignores
  failures while removing Vibe store credentials. (d) `_classify_test` uses
  substring matching, so output containing "auth" (for example "author") is
  classified as a rejection before the network checks, yielding `rejected`
  instead of `unchecked`. (e) The check record is matched only by name and
  provider; an externally replaced key with the same name inherits an old
  `ok`, and a corrupt record falls back to "connected" (fail-open,
  deliberate).
- **Impact:** None of these contradicts the ticket acceptance criteria: the
  single-tab save/select flow, the offline case, and the valid-key check behave
  as specified and are tested. The remaining risks affect multi-tab races,
  cleanup of pre-existing credentials on failed syncs, overly broad error
  classification, and externally replaced or corrupt records.
- **Evidence:** `docs/reviews/GH-373-review-1.md`, `docs/features/GH-419.md`;
  code locations `bin/web/nova-setup.js`, `src/vibe/vibe_setup_opencode.py`
  (`check_key`, `_classify_test`) and `src/vibe/vibe_keys.py` (`sync`,
  `sync_reset`); tests in `tests/unit/test_setup_opencode.py`,
  `tests/unit/test_setup_opencode_api.py`, `tests/unit/test_guides.py`,
  `tests/unit/test_keys.py`, `tests/browser/test_setup_ui.py` and
  `tests/browser/test_guides_ui.py`.
- **Next step:** Serialise `check_key` per state directory or guard it across
  tabs, preserve or restore pre-existing `auth.json` entries and clean up on
  sync failure, surface failed store cleanup in `sync-reset`, tighten
  `_classify_test`, and decide whether stale `ok` records should be invalidated
  when a key changes.

## User-local OpenCode PATH prepend is process-local

- **Observation:** After a user-local OpenCode install (B3 / GH-366), the
  setup assistant prepends `<prefix>/bin` to the `PATH` of the dashboard
  server process that performed a *fresh* install
  (`src/vibe/vibe_setup_opencode.py`, `_action_install`). The entry is lost on
  a dashboard restart, is not added when OpenCode was already present, and CLI
  runs started in another shell (`vibe run` → `bin/vibe-run.sh`) never receive
  it. Those child processes invoke the bare `opencode` command
  (`src/vibe/vibe_runner.py`, private server command), while `vibe doctor` and
  the probe resolve `~/.local/bin` independently of `PATH`.
- **Impact:** In the gaps (restart, CLI runs, shell without `~/.local/bin`),
  `vibe doctor` can report the harness as OK while an agent run fails with
  command-not-found. The in-process mitigation covers the primary dashboard
  flow directly after an interactive install.
- **Evidence:** `docs/reviews/B3-review-3.md` (finding 1 and residual risk R1)
  and `docs/reviews/B3-review-4.md` (residual risk: "The PATH mitigation is
  process-local"); tests `test_install_with_user_prefix_prepends_local_bin_to_path`
  pin the process-local behavior deliberately.
- **Next step:** Resolve the harness binary through
  `vibe_harness.binary_path` when the runner and the private server build
  their command line, or persist the PATH entry; keep the doctor/probe
  behavior as is.

## Three pre-existing settings browser tests fail or hang

- **Observation:** In `tests/browser/test_settings_ui.py`, three cases fail on
  the untouched start state: `McpLayoutTest.test_mcp_cards_show_state_toggle_and_no_entry_button`
  fails with "Der Umschaltzustand ist nicht über GET /api/mcp persistiert: True",
  `McpTest.test_mcp_masks_secrets_toggles_and_reports_test_failure` hangs past a
  240 s timeout, and `ParityTest.test_every_feature_toggle_and_project_sections`
  with `project_section='priority'` times out waiting for
  `div[data-nv-priority-strip]`.
- **Impact:** The full `tests/browser/test_settings_ui.py` run cannot be green in
  this environment; the three cases must be run separately from the settings
  navigation and structure checks.
- **Evidence:** The same three outcomes reproduce on the ephemeral start-state
  copy next to the package worktree (`vibe-GH-381-wcup24qk-baseline`) with the
  same commands, while the GH-381 navigation test and the classes
  `SettingsNavigationTest`, `SettingsStructureTest`, `FeaturesSectionTest`,
  `SettingsTest` and `ShellAndEditViewTest` are green in both runs.
- **Next step:** Fix MCP toggle persistence over `GET /api/mcp`, give the MCP
  secret-mask test a bounded wait, and restore the `priority` project section
  that `ParityTest` expects.

## GH-379: web template scaffold — review low findings not fixed

- **Observation:** Four Low findings of `docs/reviews/GH-379-review-1.md` were
  deliberately left unfixed: (a) `{{NAME}}` is interpolated unescaped into
  `templates/web/index.html`, and `vibe init` does not restrict project names
  the way `vibe new` does (`src/vibe/vibe_cli.py:1155` vs. `:1107`); (b) the
  dotfile protection in `templates/web/server.js` blocks dot segments in the
  request path, but an in-project symlink pointing at `.vibe/project.env`
  would still be served; (c) `templates/web` ships no `.gitignore`, so
  `node_modules/` (mentioned as not-to-commit in `templates/web/AGENTS.md`) is
  not ignored in generated projects — `ensure_gitignore` only adds `.vibe/`
  (`src/vibe/vibe_projects.py:364`); (d) `templates/web/AGENTS.md` offers
  `npm ci`, which fails without a committed `package-lock.json`.
- **Impact:** Local, user-controlled project scaffolding only: a crafted
  project directory name can place HTML into the generated start page, a
  project-internal symlink can expose a `.vibe/` file over the loopback
  server, `node_modules` can be committed accidentally, and `npm ci` in a
  fresh project fails until a lock file exists.
- **Evidence:** `docs/reviews/GH-379-review-1.md` findings 4, 7, 8, 9 with
  file/line references; `templates/web/` contains no `.gitignore` or
  `package-lock.json`.
- **Next step:** Escape or template-render the project name (or validate names
  in `vibe init`), resolve the symlink target against the project root before
  serving, add `node_modules/` to the generated `.gitignore`, and either ship
  a lock file or reword the `npm ci` line in the template `AGENTS.md`.

## GH-405: saving a work package drops dependency IDs without a candidate checkbox

- **Observation:** The ticket form submits the dependency checkbox list as a
  complete replacement (`bin/web/nova-project-actions.js`, submit payload for
  `action=update`). Candidates are loaded `task`/`feature` rows only, so an
  existing dependency ID that has no checkbox — a dangling reference or a
  dependency on a non-candidate ticket — is removed by the next edit of that
  work package. The dedicated bug/feedback edit flows are unaffected because
  they never send `dependencies`.
- **Impact:** Only reachable through externally edited or legacy stores; the
  UI itself never creates non-candidate dependency IDs, and validation
  rejects unknown IDs on write.
- **Evidence:** `docs/reviews/GH-405-review-1.md` finding 3
  (`bin/web/nova-project-actions.js:1062-1067`,
  `bin/web/nova-project-core.js:279`); limitation documented in
  `docs/features/GH-405.md`.
- **Next step:** Render existing non-candidate IDs as checked, read-only
  entries, or preserve them when merging the submitted payload.

## Structured editor restore tests hang in the browser suite

- **Observation:** The restore sequence of
  `tests.browser.test_agents_ui.StructuredEditorTest` hangs indefinitely
  (no test output, no completion) instead of failing. In the package worktree
  the full suite hung twice at
  `StructuredEditorTest.test_restore_brings_back_the_previous_version` (one
  run stuck for 1 h 45 min, one killed by `timeout 900` with exit 124); the
  partial log showed 39 × ok and one identical
  `FAIL (CentralVibeAgentTest.test_central_agent_card_sets_and_switches_without_reload)`,
  present in both trees. A class-only run (`python3 -m unittest
  tests.browser.test_agents_ui.StructuredEditorTest`) hung three times at
  `test_restore_selects_an_older_backup_and_restores_that_version` (killed by
  `timeout 600`, `timeout 300` and
  `PYTHONFAULTHANDLER=1 timeout -s ABRT 300`). Isolated single tests of the
  same class pass in ~2.6–2.9 s, so the hang needs the preceding restore test
  in the shared class fixture. The stack dump at hang time shows the main
  thread blocked in the Playwright sync API (`greenlet_main` → asyncio
  `run_forever` → `epoll_wait`); the fixture server log shows both saves
  succeeded, no restore POST arrives, and the poll GETs (`/api/questions`,
  `/api/vibe_agent`) keep answering 200.
- **Impact:** `tests.browser.test_agents_ui` cannot be completed in the package
  worktree, so no full-suite green run exists for that browser suite. The
  configured package gates (`bash scripts/verify.sh quick`,
  `bash scripts/verify.sh package`) do not run browser suites and are
  unaffected; unit suites and the other browser suites are green. The restore
  mechanism itself (`bin/web/nova-agents.js`, `POST /api/agent`) is untouched
  by GH-372.
- **Evidence:** The baseline copy (unchanged start state, no GH-372 changes)
  passes the same class run twice (`Ran 10 tests in 9.621s — OK`,
  `Ran 10 tests in 9.890s — OK`), but the baseline full suite also hung once
  at `test_restore_selects_an_older_backup_and_restores_that_version`
  (`timeout 900`, exit 124). With all six GH-372 production files reverted to
  the base state in the package worktree (a saved patch, re-applied
  byte-identically afterwards), the class run still hung (exit 124), so the
  hang is not caused by the GH-372 changes.
- **Next step:** Reproduce the hang with the shared fixture and investigate
  the browser/driver wait between the two restore tests; remove this entry once
  the restore sequence is stable.

## Setup tutorials end only through the × control

- **Observation:** The guided setup tutorials started from the Finish step
  ("Erstes Projekt", "Erstes Arbeitspaket", "Erste Agenten", "Erstes Team")
  disable their *Weiter* button on their last station instead of offering a
  labelled finish. In `bin/web/nova-setup.js`, `nvTutorialReveal()` sets
  `active.next.disabled = active.index >= def.stations.length - 1`, and the
  button's click handler returns without action on the last station, so the
  tour can only be left through the small `×` control in the header (labelled
  *Tutorial schließen* via tooltip and `aria-label`). This is the same
  dead-end pattern GH-410 fixed for the demo tour, in a different component.
- **Impact:** A user who reaches the last station of a setup tutorial may
  believe it is stuck, the same confusion reported for the demo tour. It is
  not a functional break: the `×` control still ends the tutorial, and
  starting another tutorial replaces the open one.
- **Evidence:** `bin/web/nova-setup.js:809` (disabled assignment),
  `:850-857` (next button with the guard that returns on the last station),
  `:838-843` (the `×` control). The GH-410 change touches only
  `bin/web/nova-demo.js`; `tests/browser/test_demo_ui.py` covers the demo
  tour, and no setup-tutorial assertion encodes a finish button.
- **Next step:** Apply the GH-410 pattern to `nvTutorialStart()`/
  `nvTutorialReveal()` — keep the primary button enabled on the last station,
  label it *Tour beenden* / *End tour*, and close through `nvTutorialClose()`
  — with its own ticket and browser coverage.

## Single-process run of test_harness and test_setup_opencode fails

- **Observation:** `python3 -m unittest tests.unit.test_harness
  tests.unit.test_setup_opencode` in one process fails in `DefaultApplyModelTest`
  with `FileNotFoundError` for `coder.md` (`tests/unit/test_setup_opencode.py:2811`)
  and `tester.md` (`:2878`) and with `'coder' != None` (`:2958`). Both modules
  pass on their own (90 and 91 tests), and the minimal combination
  `tests.unit.test_harness` + `DefaultApplyModelTest` reproduces the same
  signature (93 tests, 1 failure, 2 errors), so a side effect of `test_harness`
  changes process state that `DefaultApplyModelTest` depends on.
- **Impact:** Only ad-hoc single-process invocations of the two modules together
  are red. The configured gates are unaffected because the project runner starts
  one process per module (`scripts/run-tests-parallel.py:96-107`).
- **Evidence:** The same failure reproduces on the untouched start-state copy
  `vibe-GH-414-zfkm2dqz-baseline` (identical 1 failure and 2 errors), and
  `DefaultApplyModelTest` alone passes (3 tests). GH-414 does not touch
  `DefaultApplyModelTest`.
- **Next step:** Give `DefaultApplyModelTest` its own state directory, or reset
  the process state `test_harness` leaves behind; remove this entry once a
  combined single-process run is green.

## Development-folder error and explanation appear in English when no UI language is chosen

- **Observation:** The PO saw "The path … is too broad" in what they perceived
  as a German UI. The page language resolves from the `vibe-language` meta tag,
  then `localStorage`, then the default English (`bin/web/i18n-core.js:27`);
  the server-side default in `<state>/ui.json` is likewise English
  (`src/vibe/vibe_ui_config.py:41`). Users who never set the language get
  `lang === "en"`, so `tr()` and the backend language channel select English.
  The English sentence comes solely from the English dictionary entry in
  `bin/web/nova-setup.js` and renders only in English mode. The Start/Home flow
  still shows German server messages via `bt()` in both languages (out of
  scope for GH-415).
- **Impact:** Setup errors and explanations, including the development-folder
  rule and example added by GH-415, appear in English for users who never
  selected a language, even when they expect German. The German dictionary
  entry is now the German source text itself, so choosing German renders the
  German message.
- **Evidence:** `bin/web/i18n-core.js:27` (`readMeta() || readStored() ||
  DEFAULT_LANG`), `src/vibe/vibe_ui_config.py:41` (`DEFAULT_LANGUAGE = "en"`),
  `bin/web/nova-setup.js:5285` (the only source of the English broad-path
  message), and the GH-415 browser/unit tests in
  `docs/features/GH-415.md`.
- **Next step:** Decide the product default UI language (configuration/UI
  default vs. explicit user choice) in its own package; GH-415 keeps the
  existing defaults unchanged. Translating the `bt()` Home/Start channel would
  be a separate change.

## ToastLanguageTest setUpClass fails on origin/dev after GH-423 (pre-existing)

- **Observation:** `tests.unit.test_ui_language_consistency.ToastLanguageTest`
  fails in `setUpClass` on the merged base: its fake handler object passes a
  `SimpleNamespace` as the path helper into `vibe_web._post_run`, which now
  calls `vibe_verify_scripts.read_scripts(vibe.ppath(name))`
  (`src/vibe/vibe_projects.py:126` expects a real `paths.workspace`).
- **Impact:** The unit test errors standalone in this worktree and in a clean
  export of the merge base (`origin/dev`); it is unrelated to GH-425
  (sessions, questions, run actions, overview state card). `verify.sh quick`
  is green because it does not run unit tests.
- **Evidence:** `AttributeError: 'types.SimpleNamespace' object has no
  attribute 'workspace'` from `tests.unit.test_ui_language_consistency`
  line 1699 → `src/vibe/vibe_web.py:3556` → `src/vibe/vibe_projects.py:126`,
  reproduced on an export of `MERGE_HEAD` (`origin/dev`); fixed by giving the
  test a real path helper or stubbing `vibe.ppath` in its fake.
