# Known issues

Unresolved findings that are not fixed in the current change but are visible
and tracked. A listed issue does not waive a failing gate; the verification
baseline accepts only the exact signatures recorded in
`tests/verify-baseline.json`.

## Pylint drift in `bin/` modules (2026-12-04)

- **Observation:** `tests.unit.test_code_quality` reports 34 pylint findings
  outside its exception list in untouched `bin/` modules (`vibe-web.py`,
  `vibe_github.py`, `vibe_packages.py`, `vibe_runs.py`, `vibe_sandbox.py`,
  `vibe_storage.py`). Categories include `implicit-str-concat`,
  `possibly-used-before-assignment`, `redefined-builtin`, and `duplicate-code`.
- **Impact:** The package `full` gate can only pass through the committed
  baseline for `VERIFY_ENV=pi-aarch64-py3.14-namespaces`. The findings indicate
  real, pre-existing code-quality debt, not a runtime failure.
- **Evidence:** The unchanged start state in the package baseline checkout
  produced the identical failure signature
  `sha256:eac96ab3fec76c60ac6ae803f9a4a1f3ceac1899a2070b64d11097ad64ca8255`.
  GH-174 did not touch those modules. Fixing the findings is a separate,
  broader code-quality change.
