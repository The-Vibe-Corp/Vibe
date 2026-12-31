# Review — GH-548 (round 1)

**Change set reviewed:** the complete working-tree change against starting commit `15e857d` on `feature/korbat/gh-548`: seven modified files plus new untracked `docs/features/GH-548.md`. Runtime `TICKET-GH-548.json` and `.vibe` were excluded as instructed. There is no change-set scope gap. I inspected the source, tests, documentation, and manifest directly; I did not run tests. Read-only `git diff --check 15e857d` exited 0. All test and verification results below are **supplied evidence**, not runs performed by this reviewer.

## Acceptance criteria

### Already-merged tickets must have their branches cleaned up — Supported

- `src/vibe/vibe_runner.py:3187-3198` reconstructs the recovered `PackageState` from the existing worktree-registry entry and sets `verified_squash=1`. No registry schema change or newly persisted squash flag is needed, so legacy blocked-plus-`closed-pending` entries follow the fixed path.
- The closed-pending invariant is supported by the actual call graph. The only production call to `add_closed_pending` is in `finish_closed_package` at `vibe_runner.py:3062`. Its three callers reach it only after a successful local fast-forward (`:4591-4607`), successful GitHub merge (`:4659-4671`), or successful direct merge (`:4710-4715`). Thus the marker is historical evidence that the package reached a verified merge, although recovery does not independently re-prove that merge or compare branch tips.
- `src/vibe/vibe_remote.py:748-759` still attempts safe `git branch -d` first and uses `git branch -D` only when `verified_squash` is set. This directly addresses squash-merged branches whose tip is not an ancestor of the integration branch.
- The new recovery test at `tests/unit/test_runner_package_gates.py:647-669` creates a real non-ancestor squash-merge fixture (`:581-586`), explicitly asserts that non-ancestor precondition, runs the normal recovery process, and checks ticket completion, worktree/registry/marker cleanup, branch removal, absence of the branch warning, and that no agent starts. `assert_recovered` at `:603-617` contains the substantive branch and registry assertions.
- Supplied red/green evidence is appropriate: the new test failed before implementation with `Paketbranch wurde nicht entfernt`; after implementation, the recovery class plus cleanup tests passed (8 tests OK), with the wider relevant modules also passing.

### The ticket-closing process must be clean; old unrelated branch cleanup is not required — Supported

- Removing the successful forced-deletion warning at `vibe_remote.py:750-755` is appropriate: successful deletion is no longer reported as a warning, while failed deletion still emits `WARNUNG: Branch ... konnte nicht entfernt werden.`
- This is not a global forced-cleanup change. Recovery still requires a pending-marker ID, a currently blocked ticket, and a registered worktree/branch (`vibe_runner.py:3168-3185`). The branch-in-use guard remains at `vibe_remote.py:742-747`, and branches outside the verified path remain protected by `branch -d`. Existing tests for those guards were not weakened.
- Existing fast-forward recovery cases retain their original fixture behavior and assertions; the test change is additive apart from parameterizing the fixture for squash versus fast-forward merges.

## Documentation and manifest

`docs/features/GH-548.md`, `docs/features/current/runner.md:157-159`, and the updated limitation in `docs/features/GH-501.md:91-94` accurately describe the implementation and its remaining recovery prerequisites. The feature index links the new record.

`docs/import-manifest.json` lists the changed files and intended review path, and refreshes the byte counts/SHA-256 entries for the two manifest-scoped source files, `vibe_remote.py` and `vibe_runner.py`. The supplied final `verify.sh quick` exit 0 after the documentation-only update supports manifest validity; I did not independently recompute the hashes.

## Supplied verification and residual limitation

Supplied results include focused recovery/cleanup tests OK, `test_local_remote` 79 OK, `IntegrationVerificationTest` 4 OK, `verify.sh quick` and `package` exit 0, and all GH-548-relevant modules passing in the full run.

The supplied unflagged `verify.sh full` **did exit 7**, so this is not a green or `BASELINE-OK` full-suite result. Its two failures were HTTP `TimeoutError`s in untouched `test_project_guide` and `test_setup`; both reportedly passed focused reruns and complete module reruns. The load-related attribution is the tester’s interpretation, not independently proven here, but there is no observed failure in a changed module and no code changed afterward. The final documentation/manifest update was followed by a successful quick check. Given the direct red/green acceptance coverage and successful relevant full-run modules, this residual full-gate limitation does not warrant blocking this narrow fix. The existing verified-merge trust model also means recovery relies on the historical marker rather than revalidating the current branch tip; continuing a recovered worktree with new work remains the explicit-resume path.

**Findings:** no Critical, High, or Medium findings. No optional suggestions required.

Verdict: PASS
