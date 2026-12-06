# Review Report — GH-238 (RUN-104): opencode password off the command line

**Reviewed revision:** worktree `feature/m0p/gh-238` (start commit `c4fdb92`), uncommitted change set vs. baseline copy `vibe-GH-238-mnjr08tk-baseline`.

## Summary

The ticket's goal is fully implemented: the shared, in-process HTTP client `vibe/opencode_client.py` replaces every curl-based health probe; the password travels only in an `Authorization: Basic` header; `CURL_AUTH`/`curl_auth` and `_curl_ok` are gone; the `/global/health` fallback survives only without a password; docs and manifest were updated and the documented scope deviation (`vibe_core.py` → `vibe_services.py`/`vibe_runner.py`) is correct and justified. No Critical, High, or Medium findings. Three non-blocking suggestions remain.

**Findings:** 0 Blocker, 0 Major, 3 Minor (suggestions), 1 Nit.

## Acceptance criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | `grep -n "curl" src/vibe/` has no password-bearing hits; ideally no curl invocations | **PASS** | Own grep over `src/vibe` (case-sensitive): single hit `vibe_cli.py:2012` — doctor tool-presence check `shutil.which("curl")`, no invocation, no password. No `CURL_AUTH`/`curl_auth`/`-u`/`--max-time` remnants anywhere in `src/`. |
| 2 | During a run start, no process command line contains the password | **PASS** | Code: all runner probes go through `opencode_client.request` (`vibe_runner.py:589-603, 634-654, 786`); `_curl_ok` deleted (only reference left is the anti-regression assertion `test_private_server.py:2697-2701`); `RunConfig` has no `curl_auth` (`vibe_runner.py:83-107`); `_setup_paths` builds no auth args (`vibe_runner.py:2877-2896`); `bin/vibe-run.sh` contains no curl/password usage (grep over `bin/` negative). Tests: `tests/unit/test_opencode_client.py:266-323` (subprocess.run/Popen patched to refuse; asserts no argv element contains `opencode:`; AST check that the module does not import subprocess) and `tests/unit/test_private_server.py:2647-2732` (runner-level, incl. wrong-password rejection and fast no-server False without subprocess). Supplied: 24 OK / 28 OK+1 skip / full BASELINE-OK. |
| 3 | Health check behaves as before: running / no server / wrong password / foreign service | **PASS** | Side-by-side comparison baseline↔worktree: identical endpoint order (`/api/info` with password → False if password set → `/global/health` only without password, `vibe_runner.py:595-603`), same 2xx criterion and 2-s timeout (`_server_responds`, line 589-592), `private_server_healthy` and the 15-s start wait loop keep their checks (`vibe_runner.py:634-654, 784-802`), `server_health` keeps password-file read, `/global/health` only without password, version/`healthy` validation (`vibe_services.py:646-687`), `http_get_json` keeps the 2xx+JSON-object-or-`None` contract and IPv6 bracket handling (`vibe_services.py:599-619`). Tests: `test_opencode_client` (correct/wrong/missing password, no-auth server, dead port, timeout, header pass-through), `test_server_health` (shared server, foreign-200 rejected via version validation), `test_private_server` (Basic-auth fake server incl. wrong password), `test_local_git_runner` (`_server_responds` patch for start/reuse paths). Supplied runs green; full run BASELINE-OK. |

## Findings

### Required fixes
None.

### Suggestions (non-blocking)

1. **Minor — stale infra reference in `docs/features/B13.md:146-148`.** The historical F10-fixture paragraph still states the fixtures "use the real HTTP-curl stub (`runner_support.REAL_CURL`)". `REAL_CURL`/`install_real_curl` no longer exist (removed with this change set; grep over `tests/` is negative). As a delivery record it is acceptable, but it now describes infrastructure that cannot be found. Suggested correction: one clarifying sentence that GH-238 removed the curl stub and the fixtures now use only real HTTP fixtures plus the deterministically dead socket.

2. **Minor — ambiguous skip note in `docs/features/GH-238.md:65-68`.** The bullet reads "28 tests OK, 1 skipped (`RunnerHealthCheckProcessTest`: …)", which can be read as if `RunnerHealthCheckProcessTest` were the skipped test. It actually runs (no skip decorator; `test_private_server.py:2647-2732`); the one skip is environmental (tmux availability / nested-sandbox skip, `test_private_server.py:622, 1960`). Since this class is the direct AC2 evidence, the wording should make clear it ran green.

3. **Nit — 3xx edge is now stricter (behavior delta without caller scenario).** Baseline `curl -sf` (no `-L`) exited 0 for 3xx, so a redirecting foreign service on the port counted as "up"; `_server_responds` requires strict 2xx. Every covered scenario behaves identically, real opencode answers 200, and the stricter reading matches the documented "success only on 2xx" contract used by steering since B13. No action required; noting it so the delta is on record.

4. **Nit — `opencode_client.request` maps URL port `0` to 80 (`parts.port or 80`).** Unreachable from current callers (runner guards `if not port: return False` at `vibe_runner.py:720-722`; `http_get_json` ports come from validated paths). Optional defensive comment only.

## Deviation assessment

`vibe_core.py` (named in the ticket) does not exist in either tree — it was dissolved at GH-234/235 (confirmed: absent from `src/vibe/`, manifest entries GH-234/GH-235 document the move). Helpers now live in `vibe_services.py`, runner checks in `vibe_runner.py`; implementation follows the current layout. The deviation is documented in `docs/features/GH-238.md` (Scope note) and in the `import-manifest.json` GH-238 record. **Justified.**

## Test-infra changes (justification check)

- `install_real_curl`/`REAL_CURL`: never defined in the committed `runner_support.py` at `c4fdb92`, while three fixtures called it (red test-first state). The change set removes those call sites (`test_agent_management.py` setUp, `test_run_autostop.py` setUp, `test_project_agents.py` setUp) and health-check success is now produced by real HTTP fixtures (`SharedOpenCode`, `SharedFakeOpenCode`, `_b13_serve`) or dead-socket determinism. Justified; no assertions weakened (wrong-password and dead-port cases explicitly asserted False).
- `_curl_ok` patch sites: none existed in baseline tests; the only module patch is `_server_responds` (`test_local_git_runner.py:239-240`) with the new `(url, password=None)` signature.
- `curl_auth` contract: `test_runner_package_phases.py:224-229` asserts `RunConfig` carries **no** `curl_auth` — strengthened, not weakened.
- Install mirrors: `opencode_client.py` added to `tests/unit/test_install_lifecycle.py:48`, `tests/unit/test_setup_vibe.py:57`, and `tests/unit/runner_support.py:82` (`install_runner` copies the new module — required, otherwise every runner test would fail on import).

## Verification limits

- **No shell/test execution available in this review session** (shell permission denied). All dynamic check output (quick/package exit 0, module runs, full BASELINE-OK 3310 tests, manifest check "107 Dateien") is **supplied by the coordinator** and treated as claimed-then-accepted evidence; my contribution is static reading plus baseline-tree comparison.
- Manifest size/SHA correctness for the four changed program files is therefore not independently recomputed; I verified the GH-238 manifest record structurally (lists all 4 program files incl. the new module, scope-deviation rationale) and rely on the supplied green quick/package runs.
- `tests/verify-baseline.json` is byte-identical between both trees (no entry added/removed) — confirmed by full-file comparison.
- Transient full-run `OSError`s (test_output_view_api, test_web_api_security under 8 jobs): **no causal link found** to this change — it removes subprocesses rather than adding load, the new tests bind only ephemeral port 0, both affected modules pass in isolation (supplied), and the final full run is accepted. Environment/port contention assessment is consistent with the evidence.
- `test_private_server` remaining in the full-run known-red list is a pre-existing committed baseline exception (present identically at `c4fdb92`), not introduced here; in isolation the suite passes (supplied: 28 OK, 1 skip).

Verdict: PASS
