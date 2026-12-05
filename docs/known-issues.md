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

## Flaky models-cache timestamp comparison under full-run load

- **Observation:** `tests.unit.test_settings.ModelsCatalogTest.test_failed_refresh_keeps_persisted_enriched_info`
  compares the whole `models-cache.json` before and after a deliberately
  failed refresh. Under full-run load the file timestamp (`st`) can differ by
  one second, producing
  `AssertionError` with signature
  `sha256:56fc66af3df5997926789a1e1a93dfd2e50e629e56d3769a0d0b61dd85c179a2`.
- **Impact:** The case passed 3/3 in isolation and the whole
  `tests.unit.test_settings` module passed in isolation; the failure is a
  timing race, not a GH-203 regression. The models-cache path is unchanged by
  GH-203, and `test_settings.py` sets `VIBE_STORAGE_LOCK_DIR` explicitly.
- **Evidence:** Full run on 2026-12-05 reported the module as a new regression;
  the same test and module were green in isolation immediately afterwards. The
  message shows only the `st` timestamp differing (`…:27:51Z` vs `…:27:52Z`).
- **Next step:** Make the assertion deterministic (compare the parsed cache
  without the volatile timestamp, or freeze the clock) in a separate test
  change; do not add it to the verification baseline.
