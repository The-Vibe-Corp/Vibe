# Known issues

Unresolved findings that are visible but not fixed in this repository state. A
listed issue does not waive a failing gate; the verification baseline records
an accepted signature only for the named environment.

## Pre-existing pylint findings outside the exception list

- **Observation:** `tests.unit.test_code_quality` reports pylint findings
  outside the exception list of `tests/unit/test_code_quality.py` in untouched
  modules under `bin/`. The linted set does not include `bin/vibe_runner.py`.
  The signature is `sha256:eac96ab3fec76c60ac6ae803f9a4a1f3ceac1899a2070b64d11097ad64ca8255`
  (class `AssertionError`).
- **Impact:** The `full` gate for environment `pi-aarch64-py3.14-namespaces`
  is only green as `BASELINE-OK`; real regressions in the linted modules are
  still detected because the comparison is signature-based.
- **Evidence:** The identical failure class and signature reproduce on the
  untouched package start commit `14c3df6`, not only on the current worktree.
  The signature is recorded under the matching `VERIFY_ENV` in
  `tests/verify-baseline.json`, following `docs/verification-baselines.md`.
- **Next step:** Fix the findings module by module and remove the baseline
  entry once `tests.unit.test_code_quality` passes.
