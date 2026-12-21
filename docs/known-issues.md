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
  read-only `.vibe/project.env` has no `VERIFY_TESTS`; with the engine's
  documented `--tests tests/unit --tests tests/browser` it runs 4681 tests
  and exits 7 because the environment label matches no section of
  `tests/verify-baseline.json`, so every failed module is counted as a new
  regression (`VERIFY_RESULT: mode=full tests=4681 failed_modules=8`).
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
- **Next step:** Provide a baseline section for this environment through the
  reviewed bootstrap process, or make the browser/xdg-open suites deterministic
  in nested sandboxes. A listed issue does not waive the failing full gate.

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
