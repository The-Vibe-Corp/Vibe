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

- **Observation:** Two unchanged modules fail intermittently only under the
  parallel `full` load, not in focused runs:
  `tests.unit.test_output_view_api`
  (`SubagentLivenessProjectionTest.test_child_on_second_session_page_is_found`,
  `AssertionError`,
  `sha256:125d26998f7354bdf83088292f109a62710ec7eefe0ce939fc25d906c52dd992`)
  and `tests.unit.test_pause_after_package` (`OSError`,
  `sha256:ecf2a3481b626b9600d869237afa2fe2dcc4c4a3acfb8eaf1e73e6e3817dcc2f`,
  `[Errno 39] Directory not empty` while removing a `TemporaryDirectory`).
- **Impact:** The `full` gate for the package worktree can report exit 7 even
  when no changed module fails. The signatures are not in
  `tests/verify-baseline.json`.
- **Evidence:** GH-305 pagination case: fails intermittently on the unchanged
  baseline copy (2 of 3), one module rerun 1 of 80, next rerun 80 of 80.
  `test_pause_after_package`: 16 of 16 twice in isolation and in four
  concurrent copies. Both were observed in GH-341; the page-projection flake
  was already accepted for GH-343 and the ENOTEMPTY class was observed there
  for `test_ticket_feedback_processing`. See `docs/features/GH-341.md`.
- **Next step:** Make the two cases deterministic or isolate their temporary
  directories; do not add a baseline entry for a flaky unit test.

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
