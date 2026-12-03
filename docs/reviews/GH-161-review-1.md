## Summary

**CHANGES REQUIRED.** I reviewed the supplied GH-161 file inventory and the relevant current source, tests, and documentation. I found issues affecting the local no-network guarantee, baseline safety/content, and documented rollback.

I could not establish the *complete* change set against `e8da860`: read-only shell/Git access was rejected, so I could not verify `git status`/`git diff` or confirm that the supplied inventory includes every changed and untracked file. The ticket’s description is also a single long JSON line that the read tool truncated; the criterion labels below use the supplied review-focus labels. These limits leave the exact change set and full ticket text **NOT VERIFIED**.

## Scope/amendments

The supplied scope and inspected documentation support the three amendments:

- **No opt-in flag:** `docs/features/GH-161.md:54-56` says local projects without a foreign origin use the managed remote; it says there is no `GIT_REMOTE` switch.
- **No migration code; manual steps documented:** `docs/features/GH-161.md:57-62, 75-126` describes automatic seeding and manual migration steps, with no product migration command.
- **No T-GR6:** `docs/features/GH-161.md:70-71` explicitly excludes that hardening.

The manual rollback instructions are not effective as written; see blocker below.

## Findings

### Blocking

1. **High — Local pushes can use an agent-modified push URL and make network calls.**
   **Location:** `bin/vibe_remote.py:123-142, 426-435, 437-458`; `bin/vibe_sandbox.py:722-726`.
   **Impact:** Local-mode selection checks the fetch URL for `origin`, but the push methods use the remote name `origin`. Git can use a separate `remote.origin.pushurl`. The sandbox makes the project’s common Git directory writable to the agent, so an agent can leave a push URL pointing elsewhere while the fetch URL still identifies the managed bare repo. Runner completion may then send the branch to a network destination, contrary to the local remote’s no-network/no-token requirement.
   **Required fix:** Make local fetches and pushes use the validated managed bare-repo path directly, or verify every configured push URL is exactly that path before any push and fail closed if not. Add a regression test with a managed fetch URL and a foreign `pushurl`, asserting no external push is attempted.

2. **Medium — Baseline extraction can include tracked `.vibe` content.**
   **Location:** `bin/vibe_remote.py:269-283`; test fixture `tests/unit/test_local_remote.py:295-330`.
   **Impact:** `git archive` includes committed paths. The implementation does not exclude `.vibe`, and the test creates `.vibe` only after the commit. A project with tracked `.vibe` files therefore gets them in the agent-writable baseline, contrary to the stated “no `.vibe`” requirement and potentially exposing project configuration or credentials.
   **Required fix:** Explicitly exclude `.vibe` from the archive/extraction and add a test that commits a `.vibe` file before creating the baseline, then verifies the baseline excludes it.

3. **Medium — Baseline creation can recursively delete an arbitrary existing directory.**
   **Location:** `bin/vibe_remote.py:258-279`.
   **Impact:** The target is rejected only when its resolved path is inside the project. Any other existing directory is deleted before extraction. Resolving the target first also means a symlink target can resolve outside the project and pass the check. A mistaken or malicious `--target` can destroy unrelated data.
   **Required fix:** Restrict targets to a validated runner-owned baseline location, reject symlinks and non-owned existing destinations, and avoid deleting an arbitrary destination before a successful staged extraction.

4. **Medium — “Friendly” local-remote errors expose raw Git stderr.**
   **Location:** `bin/vibe_remote.py:69-75, 194-217, 396-424`.
   **Impact:** `_friendly()` returns captured stderr verbatim. Failures therefore surface raw `fatal:`/Git diagnostics in messages that the runner presents as user-facing blocked reasons, contrary to the error-handling criterion. Existing tests check for no traceback in one non-repository case, but do not exercise a Git command failure and assert that raw Git output is suppressed.
   **Required fix:** Present a concise user-facing reason while keeping diagnostic stderr in the log; test representative init, fetch, and push failures for friendly output and no traceback/raw Git diagnostic.

5. **Medium — Documented rollback re-enables the managed remote on the next run.**
   **Location:** `docs/features/GH-161.md:118-126`.
   **Impact:** The rollback says to remove `origin`, after which the runner supposedly returns to direct local merge. But `remote_mode()` treats a project with no origin and a data root as local, and the next `remote-prepare` recreates the bare remote and `origin`. Thus the documented rollback does not persist.
   **Required fix:** Give actionable steps that restore a non-managed origin before the next run, or explicitly document that removing `origin` alone cannot roll back while automatic bootstrap is enabled.

6. **Medium — Exact change-set review is incomplete due unavailable Git access.**
   **Location:** Change set relative to `e8da860`; ticket description at `TICKET-GH-161.json:7`.
   **Impact:** I could not compare the actual worktree with the starting commit, verify the supplied file inventory, or read the ticket description beyond the tool’s truncation. The listed inventory was supplied in the prompt, but that does not establish that no additional or omitted changes exist.
   **Required fix:** Provide the full ticket text and Git-readable status/diff evidence, then complete a review against `e8da860`.

### Non-blocking suggestions

None.

## Verification assessment

The test results are **supplied**, not run or independently reproduced by me: focused green runs, `verify.sh quick`, `package`, and the final `full` run (`tests=2893`, `failed_modules=3`, `baseline_ok=1`). The final full result is reported as baseline-only failures in `test_private_server`, `test_project_guide`, and `test_sandbox`; no baseline entry changed.

The new remote tests visibly cover bootstrap/idempotence, missing bare/base repair, foreign and GitHub handling, ff-only divergence, cleanup, adaptor delegation, and a runner closure. The supplied baseline test covers ignored/untracked `.vibe`, but not a **tracked** `.vibe` path. The supplied error test checks no traceback for a project that is not a repository, not raw stderr from a failed Git operation.

The timeout changes are reported as wall-clock bounds increased to 45 seconds without assertion changes. I did not have the Git diff needed to verify that claim against the starting commit. Not running tests myself is not a finding.

The supplied quick result reports 72 manifest files and the new module appears in `PROGRAM_FILES` (`scripts/setup-vibe.py:67`); the supplied setup tests include a check that shipped files match `PROGRAM_FILES`. I did not independently recalculate manifest hashes.

## Documentation assessment

`docs/features/GH-161.md`, `docs/features/current/runner.md`, `docs/features/current/github.md`, `SPEC.md`, and the historical cleanup document describe the new data role, local bare remote, writable scratch baseline, and preserved GitHub PR path. The feature documentation records the amendments, but its rollback guidance needs correction as noted above.

Verdict: CHANGES REQUIRED
