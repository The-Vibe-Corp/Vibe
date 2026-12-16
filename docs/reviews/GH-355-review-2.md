# Focused Re-review — GH-355 (round-1 blocker fix)

## Summary

The round-1 High blocker is removed. The abort branch now uses a valid stable error class, the fake registry in the test enforces the real class contract and checks the effective register outcome, and docs/manifest are consistent. The round-1 Minor is addressed. No new blocker found in this fix scope.

## Verification of the fix

1. **Production** — `src/vibe/vibe_runner.py:4777-4784`: `error_class="other"`, `state="blocked"`, real `code` (3), `note=message` and `error_detail=message`, with the `tee` at `:4776`. `"other"` is a member of `ERROR_CLASSES` (`src/vibe/vibe_runs.py:81`), so the real `finish` CLI accepts the argument and `RunRegistry.finish` executes. `vibe_runs.py` is unchanged — six-class contract preserved (`:81`, `:115`), no `abort` added.

2. **Test** — `tests/unit/test_runner_package_phases.py:2442-2560`: the fake `vibe_runs.py` derives allowed classes from the loaded module's `vibe_runs.ERROR_CLASSES` with a mirrored six-class fallback (`:2454-2459`), rejects an unknown class with exit 2 before writing any finish record (`:2477-2480`), and persists the effective record on a valid finish (`:2481-2483`). Assertions now require `--error-class other` (`:2549-2550`) and the effective register outcome `exit_code == 3`, `state == "blocked"`, `error_class == "other"`, `ABBRUCH` in note (`:2556-2560`). This is strictly stronger than round 1 — reverting to `abort` would leave the `start` record (running/None) and fail these assertions.

3. **Docs/manifest** — `docs/features/GH-355.md:15,35,61` now state `error_class=other` with the abort reason in note/error-detail; no `error_class=abort` remains. `docs/features/current/install-release.md:71` now reads "covers 137 files" (round-1 Minor fixed). `docs/import-manifest.json:19` describes the stable class `other`, and the `src/vibe/vibe_runner.py` entry hash was refreshed to `31129ad3…` (byte count unchanged at 165332, consistent with `abort`→`other` being equal length).

## Evidence and limits

Supplied check output: combined focused unittest `Ran 74 tests ... OK`; `verify.sh package` exit 0 (manifest 137, syntax, no-secrets OK); `verify.sh quick` exit 0. This re-review is read-only and shell was denied, so I did not rerun tests or recompute the SHA-256 hash; the manifest check result is taken from the supplied evidence and is consistent with the inspected file. The full-gate limitation remains unchanged and documented in `docs/known-issues.md`; no baseline was altered and no check weakened.

Verdict: PASS
