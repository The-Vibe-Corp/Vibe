# GH-145 — Independent Review (final)

**Reviewed revision:** branch `feature/korbat/gh-145`, start commit `c067b34`; uncommitted 26-file package (10 test modules, 15 docs, new `docs/features/GH-145.md`). Shell/Git were permission-denied in this session, so I compared the worktree with the pristine integration checkout at `c067b34` (`/opt/custom/vibe-dev/workspaces/vibe`) using read/grep.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 1.

## Findings

### Minor (suggestion, non-blocking)

1. **`tests/unit/test_license.py:74-89` — the migrated licence assertion is weaker than its “at least as strict” claim.**
   - The test now checks that the `## License` section contains ``[`LICENSE`](./LICENSE)``, the substring `commercial use`, and the substring `exception`. It no longer asserts that commercial use requires a separate commercial licence, and a denial such as “no exception for commercial use” would also satisfy the two substring checks.
   - `docs/features/GH-145.md:38-39` states “This is at least as strict as the old literal check”. That is slightly overstated for the commercial-licence obligation.
   - The current README (`README.md:215-219`) does carry a positive statement (“includes the existing exception for commercial use”), so this is a hardening suggestion rather than a demonstrated false pass. A stronger non-brittle check would assert the positive fragment actually used in the README, or require an explicit `commercial license` obligation.

## Acceptance criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Baseline failure causes correctly classified as environment vs. broken/stale tests | **PASS** | `docs/features/GH-145.md:22-31`; verified against product: `bin/web/nova-project.js:188-203,480-523,1058-1078,1159-1213`; `scripts/setup-vibe.py:43-79`; `bin/vibe_guide.py:118-123,345-366`; `templates/*/.vibe/project.env:1-6`; `docs/features/B5.md:18-32`; `scripts/build-release.py:72-82`. |
| 2 | Broken non-environment tests repaired without weakening valid checks | **PASS** | All 10 test modules inspected against `c067b34`: Nova board/badge/state-select expectations match current code; template/guide expectations match `vibe_guide.FILES` and shipped templates; install fixture now lists `vibe_keys.py`, `vibe_tickets.py`, `nova-evals.js` per `setup-vibe.py`; `test_project_write_dirs` adds only a `models-cache.json` fixture and keeps the 10 s timeout. Assertions are equal or stronger, except the Minor licence wording note above. |
| 3 | Environment failures not “tested away”; skip only on missing local setup | **PASS** | `tests/unit/test_repository_hygiene.py:104-124` skips only when `.vibe/project.env` is present but neither a test-agent template nor a local agent exists; portable AK3 assertions (`:195-221`) remain. `test_private_server`, `test_sandbox`, and the two bwrap `test_project_guide` cases are untouched. |
| 4 | Licence decision justified, not merely a weakening | **PASS (Minor suggestion)** | `docs/features/GH-145.md:33-39` gives the rationale (English README after GH-132, no SPEC clause); test is section-scoped and checks the exact LICENSE link plus the commercial-use exception. See Minor 1 for the remaining hardening opportunity. |
| 5 | Baseline correctly left unchanged | **PASS** | `tests/verify-baseline.json` content matches the base: `min_tests: 2500`, same key signatures (e.g. `9a40be07…`, `43897cf9…`), same 199-line structure. The three remaining failures are known bwrap signatures. |
| 6 | Docs: English GH-145 delivery record, README link, no home paths, redactions preserve information | **PASS** | `docs/features/GH-145.md:1-85` has ticket ID, change summary, verification, and links; `docs/features/README.md:222` links it. Grep over all changed docs found no `HOME_PATH_RE` match; the only remaining `/home/...` form is `B7-subagent-permissions.md:109` `/home/<user>/...`, which cannot match `[A-Za-z0-9._-]+`. The 16 replaced paths in 14 docs preserve worktree ID, branch, start commit, verdict, and findings (e.g. GH-101:1, GH-108:3, GH-115:5, GH-121:5, GH-58-review-1:5/19/82, GH-58-review-3:21, B7:109). |
| 7 | No production/config/threshold/baseline change; clean tree apart from package | **PASS (verification limit)** | `.vibe/project.env` is byte-identical to the base (26 lines); `tests/verify-baseline.json` key content identical; sampled `bin/vibe` and `bin/web/nova-project.js` sections identical; supplied change-set inventory contains no production file. Full `git status`/`git diff` could not be run. |

## Verification limits

- `shell` and Git commands were denied; no `git status`, `git diff`, or `git diff --check` could be executed by me. The change-set inventory is the coordinator’s supplied list, cross-checked by direct file comparison where possible.
- I did not execute tests. The reported `verify.sh full` (exit 0, `BASELINE-OK`, 2828 tests, 76/79 modules), `verify.sh quick` (exit 0), doc-focused `Ran 76 OK (skipped=1)`, zero home-path findings, and clean `git diff --check` are supplied evidence, not my observations.
- Full byte equality of `tests/verify-baseline.json` was not proven; I compared its size, structure, `min_tests`, and representative signatures.
- Production non-change is supported by the supplied inventory and spot checks, not by a complete worktree diff.

Verdict: PASS
