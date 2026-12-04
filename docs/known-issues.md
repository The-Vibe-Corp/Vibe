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
