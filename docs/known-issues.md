# Known issues

Unresolved findings that are visible but not fixed in this repository state.
A listed issue does not waive a failing gate; the verification baseline
records the accepted signature only for the named environment.

## Pre-existing pylint findings outside the exception list

- **Observation:** `tests.unit.test_code_quality` reports 34 pylint findings
  outside the exception list of `tests/unit/test_code_quality.py` across the
  16 linted `bin/*.py` modules (for example `too-few-public-methods`,
  `global-statement`, `possibly-used-before-assignment`, `implicit-str-concat`
  and `duplicate-code`). The finding set is unchanged at package start commit
  `14c3df6` and only one allowed `too-many-branches` was added by GH-175 in
  `bin/vibe_sandbox.py`.
- **Impact:** The `full` gate for environment `pi-aarch64-py3.14-namespaces`
  is only green with `BASELINE-OK`; real regressions in those modules are still
  detected because the comparison is signature-based.
- **Evidence:** The same failure message and signature
  `sha256:eac96ab3fec76c60ac6ae803f9a4a1f3ceac1899a2070b64d11097ad64ca8255`
  reproduce on the untouched start-state copy of `14c3df6` and on the current
  worktree. The signature was added to `tests/verify-baseline.json` under that
  environment in the GH-175 package, following `docs/verification-baselines.md`
  (module and comparison evidence also in `docs/features/GH-175.md`).
- **Next step:** Fix the findings module by module and remove the baseline
  entry once `test_code_quality` passes.
