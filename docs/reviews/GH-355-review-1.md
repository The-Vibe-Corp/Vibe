# Independent Review — GH-355 (round 1)

## Summary

The package correctly removes the personal `$HOME` path, makes the acceptance hash install-relative/configurable, ships reproducible artifacts via setup, adds real pre-loop abort logging, and preserves generic (V-015) behavior. Tests, docs and manifest are largely accurate and the full-gate limitation is documented honestly.

One High-severity defect blocks acceptance: the abort path passes `error_class="abort"` to the run registry, but `"abort"` is not a valid stable error class. The real `vibe_runs` CLI rejects it at argument parsing, so `register_finish` never actually closes the run with the real exit code — the exact `Exit None` symptom this ticket fixes. The only test for register closure uses a fake `vibe_runs.py` that records argv without validating the class, so it locks in the broken behavior.

Finding counts: Critical 0, High 1, Medium 0, Minor 1 (optional).

## Acceptance criteria

- **A1 (no personal path)** — PASS. `src/vibe/vibe_runner.py:92-95, 3313-3317, 3321, 3373` resolve the hash from `VERIFY_HASH_FILE` or `<install>/verify/verify.sha256`; the hardcoded `os.environ.get("HOME","")+"/.config/schreibfuchs-verify.sha"` is gone. No `schreibfuchs-verify` remains in `src/` or `scripts/`. Tests: `test_runner_package_phases.py:2401-2418` (install-relative default, HOME absence, override).
- **A2 (fresh install / clear incomplete report)** — PASS with documented limitation. `scripts/setup-vibe.py:1389-1395` installs `data/verify/*` conditionally; `:2144-2169` checks existence + SHA consistency with a `Setup erneut ausführen` hint. Tests: `test_install_lifecycle.py:317-399`, `test_run_control.py:3105-3145, 3352`. Limitation (`verify.sh` not shipped, no `VERIFY_FULL`) is honestly recorded in `docs/features/GH-355.md:85-91`.
- **A3 (abort logged + register gets real exit code)** — NOT MET. Logging is fixed (`check_hash` `tee` at `vibe_runner.py:1167-1172`; `_main` `tee` at `:4776`), but the register finish is broken — see Finding 1. `check_hash` is called from `_package_select_phase` (`:3612`, after `register_start` at `:4648`), so `run_id` is available; the failure is solely the invalid error class.
- **A4 (tests: configurable path pos/neg, log on SystemExit, generic unchanged)** — Partially met. Positive/negative path and log assertions are real (`test_runner_package_phases.py:2394-2440`; `test_run_control.py:528-540, 2382-2392`). The "register with real exit code" assertion exists (`:2442-2520`) but is ineffective against the real registry — see Finding 1.

Generic V-015 preservation: PASS (`vibe_runner.py:1156-1157` early return; `test_run_control.py:528-540`; `docs/features/V-015.md:94-98`; `docs/features/GH-68.md:281` marks D-15 resolved).

## Findings

### Required fix

**High — abort `register_finish` uses invalid error class `abort`, so the run registry never receives the exit code.**
- Location: `src/vibe/vibe_runner.py:4777-4784` (`error_class="abort"`); destination `src/vibe/vibe_runs.py:81` (`ERROR_CLASSES` = auth/quota/network/other/signal/opencode_version, no `abort`), `:112-117` (`clean_error_class` raises `ValueError` for unknown), `:1938-1942` (CLI `type` wrapper → `argparse.ArgumentTypeError`), `:1977` (`finish` parser uses that type).
- Consequence: in a real installation, `register_finish` invokes `vibe_runs.py finish ... --error-class abort`; argparse aborts with exit 2 before `RunRegistry.finish` (`:2112-2121`) runs. The registry entry keeps no exit code/state — the original `Exit None` bug persists. `_run_logged` ignores the subprocess code, so the failure is silent beyond an argparse error in the log.
- Test gap: `tests/unit/test_runner_package_phases.py:2446-2458` installs a fake `vibe_runs.py` that records argv without validation, and `:2519-2520` asserts the literal `"--error-class","abort"`. The test therefore enforces the broken value and cannot catch the real CLI rejection. `docs/features/GH-355.md:34-35, 58-59` also claims `error_class=abort` works.
- Recommended correction: pass a valid stable class (e.g. `error_class="other"`) or omit `error_class` on the abort path (keep the `note`/`error_detail` describing the abort), and update the assertion to check the effective class/registry outcome rather than the literal `abort`. If `abort` is genuinely required, it must be added to `ERROR_CLASSES` with the UI contract and the six-class test updated — but that conflicts with the stable-six-classes contract and should be justified explicitly. Re-run the focused abort test and `verify.sh quick/package` after the change.

### Optional suggestion (non-blocking)

- **Minor:** `docs/features/current/install-release.md:71` still says the manifest "covers 124 files" although the manifest now covers 137 (already stale in the baseline, but this file was edited by the package). Refresh the count while the file is touched.

## Verification evidence / limits

Production diff was reconstructed against the supplied starting commit via the `-baseline` copy (`git`/`shell` were denied in this read-only subagent); all listed changed/new files were inspected. Supplied check output (focused runs green, `quick`/`package` exit 0, manifest OK 137, full gate exit 6/7) was treated as orchestrator-provided claims — I did not rerun tests or recompute SHA-256 hashes. The full-gate exit 7 is honestly documented in `docs/known-issues.md:86-109` and `docs/features/GH-355.md:74-83`; no baseline was changed and no check was weakened. The blocking defect above is established by direct code inspection and is independent of the un-rerunnable full gate.

Verdict: CHANGES REQUIRED
