# Review Report — Package GH-177 "Harden git polling in web UI" (Round 1)

## 1. Worktree / commit

- Worktree: `/var/log/custom/vibe-dev/worktrees/vibe-GH-177-074zsl84`, branch `feature/korbat/gh-177`, start commit `14c3df6` (per package facts; worktree reported clean at baseline).
- All package changes were present **uncommitted** at review time. Shell/git execution was denied for this review, so the diff was reconstructed by direct file comparison against the preserved unchanged start-state worktree `/var/log/custom/vibe-dev/worktrees/vibe-GH-177-074zsl84-baseline` (verified to be at start state: its `vibe_services.py` lacks the cache, `vibe_core.git_run` lacks `timeout`, `test_git_polling.py` does not exist).

## 2. Change set inspected

Confirmed present and inspected in full or in the relevant regions:

- `bin/vibe_core.py` — adds `GIT_MAX_CONCURRENCY = 2` + process-wide `threading.BoundedSemaphore`; `git_run(root, *args, timeout=60)` wraps `run()` in the semaphore and forwards the timeout; `git_info(name, timeout=60)` passes it to all three git calls; CLI default stays 60 s. Structural symbol comparison against the baseline worktree shows no other added/removed/renamed symbols.
- `bin/vibe_services.py` — adds `threading` import, `GIT_UI_TIMEOUT = 8`, `GIT_STATUS_TTL = 2.0`, per-project-name cache `(expiry, tuple)`, per-project cold-start locks, single-flight refresh marker set, `_refresh_git_info` (daemon, failure backoff), `git_info_snapshot` (TTL hit → return; expired → serve stale + one background refresh; cold → dedupe under project lock), `reset_git_info_cache` test hook; `project_row` now uses the snapshot.
- `bin/vibe_github.py` — adds `TIMEOUT_GIT_LOCAL = 10` and applies it to the local read-only call sites (`current_branch` symbolic-ref, `remotes` remote -v, `_local_push_state` rev-parse, `_revision_compare_local` rev-list, `branches` for-each-ref); `TIMEOUT_GIT = 120` and the `git()` default unchanged. Symbol sequence otherwise identical to baseline.
- `bin/web/app-api.js` — 5 s project-list tick now skips while a request is in flight (`busy`), while `document.hidden`, and keeps tab/input guards; 2 s detail tick gets independent `runBusy`/`agentsBusy` guards plus `document.hidden`. Rest of file unchanged.
- `tests/unit/test_git_polling.py` (new, 15 tests), `tests/unit/test_project_view.py` (`StubVibe.git_info` gains `timeout=60` kwarg; `no_network_git` fixture forwards `**kwargs` to real `vibe_github.git`), `tests/unit/test_ui_style_reference.py` (only the `app-api.js` pin hash changed — verified against baseline, all other pins byte-identical), `tests/unit/test_run_control.py` (only `WebRunApiTest.tearDownClass`: `cls.tmp.cleanup()` replaced by a 2 s bounded retry on `OSError`, re-raising at the deadline).
- `tests/verify-baseline.json` — exactly one added entry (`test_code_quality`, AssertionError, `sha256:eac96ab3…`) under `pi-aarch64-py3.14-namespaces`; `min_tests` unchanged; nothing removed.
- `docs/import-manifest.json` — new GH-177 `aenderungen` entry (four files, accurate German description); per-file bytes/SHA-256 catalog consistency covered by the supplied quick check.
- `docs/features/GH-177.md` (new, English) — accurate, proportional.
- Directory sweeps (bin/, tests/unit/, scripts/, docs) found no unexpected new or additional modified files; only runtime `__pycache__` artifacts from test runs.

## 3. Method / evidence boundary

- **Independently inspected:** all source/test/doc changes listed above, by file comparison against the start-state worktree; concurrency, cache, timeout, and race analysis done by code reading.
- **Supplied check output (not re-run by me; shell denied, and the full suite was explicitly not to be re-run):** `test_git_polling` 15 OK, `test_project_view` 31 OK, `test_run_control` 82 OK, `verify.sh quick` exit 0 (103 manifest files, syntax, secrets), `verify.sh full` exit 0 `BASELINE-OK` (`tests=2934 failed_modules=4`, the four baselined modules), and the red-before-green failure list. These are internally consistent (e.g., `test_ui_style_reference` passing in the full run confirms the updated `app-api.js` hash matches the file; `min_tests=2500 ≤ 2934`).
- **Not independently verifiable by me:** recomputation of SHA-256 values (manifest hashes, style pin, baseline failure signature) and the claimed identical 34-finding `test_code_quality` reproduction on the unchanged worktree. I confirmed the comparison worktree exists and is at the unchanged start state, but did not re-run the module there. These remain supplied claims, judged coherent and falsifiable as stated.

## 4. Acceptance criteria

**B1 (High) — cache per project + dedupe parallel requests; parallel polls ≤ 2 concurrent git processes: MET.**
- Semaphore bound: `git_run` holds `BoundedSemaphore(2)` for the whole `subprocess.run` (including timeout kill/reap, so no slot leak). The only in-web-process callers are `git_info`'s three calls (verified by grep); `vibe_cli`'s use runs in a separate process. Test `test_concurrent_git_run_never_exceeds_max_concurrency` pins peak ≤ limit at the `run()` seam (the correct seam: one `run()` = one git process).
- Cache + dedupe: TTL 2 s keyed by project name; parallel cold callers share one computation via per-project lock (proven by the 12-thread barrier test asserting exactly one `git_info` call and identical results); expired values are served while exactly one background refresh runs (proven with a blocked-refresh test asserting the refresh was in flight, not completed). Thread-safety reviewed: all cache/lock-table accesses are under the global lock, lock ordering is consistent (project → global, never inverse), no nested acquisition in `run()`, exceptions release locks via `with`. `_git_info_refreshing` guarantees ≤ 1 refresh thread per project; failure backoff bounds retry spawning.
- The ticket's file references (`vibe:498-506`, `vibe:191`) are stale post-GH-171; the logic now lives in `vibe_core.py` and the routing (`vibe-web.py:1504` → `project_row` → snapshot) is intact. `vibe-web.py` verified unchanged (same line count, identical tail, handler calls match).

**B2 (Medium) — decouple status polls via collector/server snapshot; stable response time, no thread stacking: MET in substance.**
- Implemented as a server-side snapshot with stale-while-revalidate rather than a dedicated collector thread — a design deviation from AP6 §4.5's letter, but the acceptance criteria (stable response time, no thread stacking) are what govern: after warm-up, handlers never wait on git (stale served immediately, asserted < 1 s in the test); background work is bounded to one refresh thread per project and ≤ 2 concurrent git processes; handler threads no longer accumulate on git calls. The frontend tick guards remove client-side overlap. With the 5 s poll vs. 2 s TTL, steady-state polls are pure cache/stale reads.
- Cold-start note: the very first request per project (per process) still pays one bounded git computation (≤ 8 s per call); acceptable and bounded.

**B3 (Medium) — UI git timeouts 5–10 s, bounded concurrency; a hanging git call blocks a request < 10 s: MET under the criterion's per-call reading.**
- UI snapshot path: 8 s per git call (`GIT_UI_TIMEOUT`), asserted ≤ 10 and actually forwarded (test verifies `[7,7,7]` reach all three calls; default 60 s preserved for the CLI). `vibe_github` local reads: 10 s (`TIMEOUT_GIT_LOCAL`), asserted at all five sites; network/`fetch/pull/push` keep 120 s (also re-pinned by the existing `test_project_view` 120 s test, which still passes).
- "A hanging git call blocks a request < 10 s": each individual hanging invocation is cut off at 8 s (snapshot) or 10 s (vibe_github local); 10.0 s sits at the upper edge of the sanctioned 5–10 s measure, not below it, which I read as within the measure's intent. Concurrency is bounded (semaphore). Cumulative worst case if *several sequential* calls hang is higher (git_info ≈ 3×8 s; a detail open's GitHub block up to ~5×10 s) — see minor suggestions; the criterion as written ("ein hängender Git-Aufruf") is per call and is satisfied, and the semaphore-induced queueing is the intended effect of bounding, not a hanging-call block.

## 5. Baseline / verification findings

- The single added baseline entry follows the documented procedure: same-`VERIFY_ENV`, comparison against an unchanged reference state (the preserved start-state worktree), no `min_tests` change, no entry removal, no private paths/secrets, and the shared-baseline scope implications are acknowledged. The `head_of_vibe` env already carries a `test_code_quality` entry (different signature), consistent with known pre-existing backlog in that module. The changed files are inside the pylint module list, so the claim that the unchanged run produces the *identical* signature is meaningful: it implies the new code added no findings. This is supplied evidence I could not re-execute; recorded as such. Per `docs/verification-baselines.md`, `BASELINE-OK` does not normalize the 34 pre-existing findings — they remain backlog.
- The `test_run_control` teardown change does **not** weaken assertions: it only retries `tmp.cleanup()` on transient `OSError` for ≤ 2 s after the server process is already reaped, and re-raises at the deadline; a persistent leak would still fail the module. No product assertion is touched. Legitimate.
- Exit 6/7 semantics untouched; no gate commands, thresholds, or permissions were modified (`scripts/` byte-identical file set).

## 6. Diff discipline

No unrelated changes found. Manifest entry and hashes consistent (supplied quick check; entry text matches the actual implementation). No secrets introduced (new code contains none; `mask_url`/credential handling untouched). Feature doc is English, proportional, and accurate except for one staleness nuance below.

## 7. Minor suggestions (non-blocking)

1. **Suggestion — `bin/vibe_github.py:96-99,804-806`:** the new comment lists `rev-parse` among the short local ops, but `_object_present`'s `rev-parse` still uses the 120 s default. It is only reachable via `remote=True` (not the dashboard polling path), so it is not a B3 violation; either pass `TIMEOUT_GIT_LOCAL` there or narrow the comment so it doesn't overstate coverage.
2. **Suggestion — `vibe_services._refresh_git_info` failure path untested:** the backoff-on-failed-refresh behavior (extend stale value, no per-poll thread storm) has no test in `test_git_polling.py`. Also the inline comment "Mindestens 1 s Pause" describes a lower bound while the effective backoff is `max(2.0, 1.0)` = 2 s; a one-word comment fix would avoid confusion.
3. **Suggestion — cumulative-bound note:** `docs/features/GH-177.md` states status "may be up to 2 s stale by design", but during a slow or repeatedly failing refresh the served value can be older (refresh worst case ≈ 3×8 s; failure backoff extends further). Worth one clarifying sentence; likewise a note that several *sequentially hanging* calls can cumulatively block a request longer than 10 s even though each call is bounded < 10 s.
4. **Suggestion — vibe_github local reads are outside the semaphore:** parallel project-detail opens can run more than two concurrent `vibe_github` git processes (they are timeout-bounded but not semaphore-bounded). This is outside B1's referenced scope (project_row/git_info) and detail opens are not polls, so it does not affect the acceptance check; a follow-up could route these through the same bound if load ever warrants it.

## 8. Critical / High / Medium findings

None. All three acceptance criteria are implemented and evidenced; the baseline addition is legitimate and documented; the teardown change preserves assertion strength; the change set is disciplined and complete.

## 9. Evidence gaps (explicit)

- All check-run outputs cited above are **supplied** by the coordinator; I could not execute git, tests, or hash utilities (shell denied; full-suite re-run prohibited for this review). Hash values, the red-before-green sequence, and the baseline comparison run are accepted as coherent supplied evidence, with the comparison worktree's start-state independently confirmed.

Verdict: PASS
