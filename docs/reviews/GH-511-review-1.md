## Review — GH-511 (round 1)

**Change set reviewed** (starting commit `6050859`, working tree): `src/vibe/vibe_tmux.py`, `src/vibe/vibe_cli.py`, `tests/unit/test_lifecycle.py`, `docs/features/README.md`, `docs/import-manifest.json` modified; `docs/features/GH-511.md` untracked. `git status --short` shows exactly these six paths; `TICKET-GH-511.json` excluded as runtime state; no baseline, verification-tooling, or unrelated files touched.

### Acceptance criteria — satisfied

- **Bounded post-kill retry for async tmux teardown:** `tmux_wait_session_state` (`src/vibe/vibe_tmux.py:549-578`) polls `tmux_session_state` with identical parameters (`own_socket`, `tmux_tmpdir`, `tmux_server`, `exact`), repeating only while the result is `None`, with `timeout=3.0` / `interval=0.05` and a `time.monotonic()` deadline. `True` and `False` return immediately; exhausting the deadline returns the last `None`. This is minimal and keeps `time` already imported (`:11`).
- **Strict classification and honesty preserved:** `tmux_results_state` (`src/vibe/vibe_tmux.py:101-119`) is unchanged — only `can't find session`, `no server running`, or empty exit-1 output classify as `False`; `server exited unexpectedly` remains `None`. `_stop_instances` (`src/vibe/vibe_cli.py:1965-1978`, `:1989-2001`) still branches `after is True` / `after is None` → failure, exit 1, registry entry preserved; `None` is never treated as absence.
- **Both registry and legacy paths covered:** `tmux_wait_session_state` is imported (`src/vibe/vibe_cli.py:173`) and used on the registry-entry path (`:1965`) and the legacy canonical-session path (`:1989`). Tests `test_registry_stop_retries_transient_unverifiable_post_kill_state` (`tests/unit/test_lifecycle.py:1333`), `test_legacy_stop_retries_transient_unverifiable_post_kill_state` (`:1360`), and `test_registry_stop_fails_and_preserves_entry_when_post_kill_state_stays_unverifiable` (`:1379`) exercise all three via real CLI subprocesses and a stateful fake tmux (`:299-373`) whose `server exited unexpectedly` → `can't find session: vibe-server` transition meaningfully reproduces the observed failure; assertions check exit code, message, success output, and registry contents. No checks were weakened.
- **Docs and manifest:** `docs/features/GH-511.md` accurately describes outcome, strictness, changes, and verification; `docs/features/README.md:169` links it. `docs/import-manifest.json` adds the GH-511 `aenderungen` entry (`:2-15`, including the forthcoming `docs/reviews/GH-511-review-1.md`) and updates byte sizes/SHA-256 for `src/vibe/vibe_cli.py` and `src/vibe/vibe_tmux.py` (`:5035-5038`, `:5240-5243`).

**Supplied verification evidence (not re-run by me):** tester red run (2 transient tests failed with exit 1 "nicht prüfbar"; persistent guard passed); focused fixed runs 3 tests OK (3.760 s), `InstanceRegistryStopTest` + `ManagedProcessTest` 14 tests OK (15.802 s); `verify.sh quick` exit 0 (including `check-import-manifest.py`, which verifies bytes and SHA-256), `package` exit 0; `full` exit 0 with `VERIFY_RESULT: mode=full tests=4766 failed_modules=8 baseline_ok=1`, `tests.unit.test_lifecycle` 38 tests OK in 128.772 s, all 8 failed modules baseline-known. This supports all criteria; I did not independently recompute manifest hashes or execute tests (read-only role).

### Optional suggestions (non-blocking)

- **Minor suggestion:** `tmux_session_state` calls `vibe_git.run` with the default 60 s subprocess timeout, so a stalled `tmux has-session` could extend a stop well past the 3 s retry deadline. Passing a short per-call timeout (or bounding the remaining deadline) would make the documented 3 s bound a hard wall-clock bound.
- **Minor suggestion:** `stateful_fake_tmux_bin` returns a call log that the three tests discard (`_log`); asserting the post-kill `has-session` count would make the retry/persistence behavior explicit rather than implicit in the outcome.

No Critical, High, or Medium findings.

Verdict: PASS
