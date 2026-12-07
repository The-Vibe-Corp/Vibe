# Review Report — GH-261 “Model list in settings not working”

**Reviewed revision:** branch `feature/m0p/gh-261`, starting commit `41cf2dd`, uncommitted working tree.
**Change set inspected:** `src/vibe/vibe_models.py`, `tests/unit/test_model_catalog.py`, `docs/import-manifest.json` (tracked; `git diff --numstat`: 6/1, 41/0, 10/2) and `docs/features/GH-261.md` (new, untracked, 79 lines). I also read the Trilium page `Lt5GGa71GPkG` (“GH-261 Modellliste in den Einstellungen reparieren”).

**Summary:** The fix is correct and minimal. It sends an explicit `User-Agent` through a `urllib.request.Request` on the default urllib path, leaves the fetcher hook, `file://` support, timeout, size limit, and error aggregation intact, and adds an appropriate regression test plus a guard test. The manifest and delivery record are consistent with the change. No Critical, High, or Medium finding.

**Finding counts:** Critical 0 · High 0 · Medium 0 · Minor 2 (optional suggestions).

## Acceptance criteria

The ticket states no formal criteria; the rows below are derived from the ticket text and project rules.

| Criterion | Status | Location / evidence |
| --- | --- | --- |
| models.dev request no longer uses the rejected default client identity | PASS | `src/vibe/vibe_models.py:725-726`: `Request(target, headers={"User-Agent": MODELS_DEV_USER_AGENT})` then `urlopen(request, timeout=timeout)`. Live 403→200 reproduction is supplied by the coordinator; I could not re-check it (webfetch denied, see limits). |
| Source kept working rather than replaced blindly | PASS | Root cause is a request defect, not an unreachable source; the repair is the smallest correct change. Documented at `docs/features/GH-261.md:17-26`. |
| `fetcher(url, timeout)` hook preserved | PASS | `src/vibe/vibe_models.py:722-723` unchanged; existing test `tests/unit/test_model_catalog.py:677-686`. |
| `file://` URLs still work | PASS | The `Request` object is accepted by urllib’s file handler; existing test `tests/unit/test_model_catalog.py:700-708` exercises the real urllib path via `VIBE_MODELS_DEV_URL`. Also used by `tests/unit/test_settings.py:1738-1746`. |
| Timeout, size limit and collected-error contract preserved | PASS | `src/vibe/vibe_models.py:726-735,742-751`; the new HTTPError test `tests/unit/test_model_catalog.py:764-774`. |
| No file access at import | PASS | `MODELS_DEV_USER_AGENT` is a literal (`src/vibe/vibe_models.py:29-32`); no new import-time call or read. |
| Regression test is red before and green after the fix | PASS (supplied evidence; logic verified statically) | `tests/unit/test_model_catalog.py:737-762`: before the fix `args[0]` was a `str`, so `assertIsInstance(..., Request)` at line 756 fails; after the fix the UA header and `timeout=7` are asserted. Reported: before 1 failure, after 8/8 OK. |
| Manifest entry matches the final file and is justified | PASS with stated limit | `docs/import-manifest.json:2831-2835` (path/bytes/SHA) and `:2552-2558` (GH-261 reason). I could not recompute the digest; the supplied full run’s `test_import_manifest` module is not among the failing modules, which indirectly validates the entry via `scripts/check-import-manifest.py` (scope `src/vibe`). The coordinator’s independent re-check (51999 bytes, `c04ac0ae…`) is supplied evidence, not mine. |
| Delivery record is accurate, English, has valid links, no private paths | PASS | `docs/features/GH-261.md:1-79`; both linked docs exist (`docs/MODELS.md`, `docs/features/current/agents-models.md`). Claims match the diff and supplied runs; the pre-existing failure claim is corroborated below. |
| Additional Trilium documentation exists (project rule) | PASS | German page `Lt5GGa71GPkG` describes goal, cause, implementation, a how-to and checks; consistent with the delivery record. |
| Scope contains only package changes | PASS | Baseline-vs-worktree directory comparison (`git diff --no-index --stat`) shows only the four package files; remaining differences are runtime/check artifacts (`__pycache__`, `.ruff_cache`, `.vibe`, `TICKET-GH-261.json`, runner `AGENTS.md`). |
| No new test regressions attributable to GH-261 | PASS | No GH-261 test is red; the two new signatures are traced to an unchanged GH-258 document, see below. |

## Findings

### Required fixes
None.

### Optional suggestions (Minor, non-blocking)
1. **`tests/unit/test_model_catalog.py:756-762`** — the test asserts only that the UA is non-empty; it does not assert the exact UA constant or the request URL. A wrong UA value or wrong target would still pass. Suggested correction: assert `headers.get("user-agent") == self.models.MODELS_DEV_USER_AGENT` and `request.full_url == "https://example.invalid/api.json"`.
2. **`src/vibe/vibe_models.py:32`** — `MODELS_DEV_USER_AGENT` says `vibe/1.0` while `VERSION` is `0.20.0`, which can mislead server-side logs. Suggested correction: use a versionless identity such as `vibe (+https://github.com/The-Vibe-Corp/Vibe)`, or derive the version at call time without a file read. If the source changes, refresh the manifest bytes/SHA-256 and rerun the manifest check.

## Pre-existing verification issue (not a GH-261 finding)

`bash scripts/verify.sh full` is reported as exit 7 (3385 tests, 91/99 modules), i.e. not `BASELINE-OK`. The two new signatures (`test_release`, `test_repository_hygiene`) are caused by the absolute home path in **`docs/reviews/GH-258-review-1.md:3`**, which is a tracked file unchanged since `41cf2dd` (`git diff 41cf2dd -- docs/reviews/GH-258-review-1.md` is empty; the baseline directory comparison also shows no change). Both scanners (`tests/unit/test_release.py:316-348`, `tests/unit/test_repository_hygiene.py:273-299`) read tracked file contents, so the failure is independent of the GH-261 diff. `tests/verify-baseline.json:112-119` still holds older signatures (`a232e95f…`, `baeaed07…`), which explains the exit 7.

Recommended correction for the coordinator/runner, outside this package: redact that path in a separate hygiene step or update the baseline through the reviewed merge process, then rerun `full`. GH-261 should not edit another package’s saved review evidence, and it does not.

## Verification limits

- Shell access was heavily restricted: only `git diff` (including `--no-index`) worked; `git status`, `git ls-files`, `python3`, `sha256sum`, and `wc` were permission-denied. Untracked-file enumeration was therefore done by comparing the start-state baseline copy with the worktree per directory, not by `git status`.
- I could not run any test or verify the focused red/green runs; those results are supplied by the agents, and I verified the red logic statically.
- I could not recompute the manifest byte count or SHA-256; verification is indirect (full-run manifest test) plus the coordinator’s supplied re-check.
- I could not reproduce the live models.dev HTTP 403/200 behavior: the Code Mode `fetch` tool was permission-denied (“webfetch”). The root-cause claim rests on the coordinator’s reproduction; the header fix itself is statically correct.
- The settings UI behavior was not exercised; the change is at the HTTP boundary and existing refresh-path tests use a local models.dev stub.

Verdict: PASS
