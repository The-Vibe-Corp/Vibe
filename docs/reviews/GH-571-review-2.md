# GH-571 Focused Re-review — Round 2

## Scope and evidence

Re-reviewed the cumulative workspace diff against `5b6572c`, concentrating on the round-1 corrections in `vibe_storage.py`, `vibe_web.py`, `vibe_chat.py`, their tests, and the updated documentation/manifest. The saved round-1 report and new untracked review file were also inspected. No files were modified and no tests were run during this review; verification results below are supplied evidence.

## Round-1 findings

### High 1 — Replacement dashboard’s own lock blocked orphan recovery: RESOLVED

- `held_lock_foreign()` now excludes the caller’s own registry entry while probing for a foreign `flock` (`src/vibe/vibe_storage.py:594-607`).
- `_reconcile_orphan()` uses that foreign-lock check, protects matching local jobs through `_local_job_matches()`, and still requires agent leader/group liveness to be gone (`src/vibe/vibe_chat.py:914-957`). This preserves active local jobs while allowing a replacement dashboard to recover non-local dead jobs.
- `test_self_held_runtime_lock_without_local_job_reconciles_dead_job`, the surviving-agent variant, and the matching-local-job test exercise the new distinctions (`tests/unit/test_chat.py:4421-4566`).
- `ChatApiEnvelopeTest.test_restarted_dashboard_own_lock_reconciles_dead_running_job` starts a real replacement dashboard, confirms its lock is active from another process, verifies persisted `error`/`job.failed`, and successfully starts a higher-generation job (`tests/unit/test_chat.py:6283-6378`). Existing crash-takeover coverage complements this restart-path test.

### Medium 2 — No-`fcntl` ownership failed open: RESOLVED

- Without `fcntl`, both active and foreign lock queries now fail closed (`src/vibe/vibe_storage.py:577-607`), preventing automatic orphan reconciliation when lock ownership cannot be determined.
- `prepare_runtime()` retains the previous `active_web_owner(..., ignore_pid=os.getpid())` refusal before token, instance, or owner modification (`src/vibe/vibe_web.py:212-250`).
- `PrepareRuntimeOwnerTest.test_live_owner_blocks_binding_without_fcntl` uses a real owner process with `fcntl=None`, verifies refusal and byte-preserved binding files, then verifies takeover after owner termination (`tests/unit/test_settings.py:2256-2337`).
- `test_missing_fcntl_fails_closed_for_orphan_reconciliation` confirms that a dead running record remains unchanged when lock ownership cannot be checked (`tests/unit/test_chat.py:4568-4598`).

### Medium 3 — Unsupported schemas could be overwritten with generation reset: RESOLVED

- `_valid_job_schema()` and `_has_unsupported_job_schema()` distinguish unsupported existing files from supported/missing input (`src/vibe/vibe_chat.py:457-480`).
- `start_job()` refuses before spawning, `_running_job()` fails closed, and `_persist_record()` rechecks under the write lock and returns `False` without writing (`:541-558`, `:1010-1023`, `:1854-1864`).
- `test_future_schema_job_is_never_spawned_over_or_overwritten` verifies no spawn, byte-identical preservation of a generation-7/schema-999 file including its future field, and `False` from both write paths (`tests/unit/test_chat.py:5464-5556`).

### Minor 4 — Huge JSON integers raised `OverflowError`: RESOLVED

- `_timestamp_value()` now catches `OverflowError` (`src/vibe/vibe_chat.py:416-424`).
- `test_huge_integer_timestamps_fall_back_to_zero` covers `10**400` in `timeout`, `started`, `ended`, and `progress.at`, including the public view (`tests/unit/test_chat.py`, `test_huge_integer_timestamps_fall_back_to_zero`).

## New findings and documentation

No new Critical, High, or Medium finding was identified in the corrections. The ADR’s D2/T9/T15 and schema-preservation rules, living support-chat documentation, GH-571 feature record, known-issues entry, and manifest now match the revised foreign-lock/local-job and fail-closed behavior. The manifest includes the round-1 report and refreshed production hashes; supplied manifest and documentation checks are green.

Supplied final verification is strong: authorized `bash scripts/verify.sh full` exited 0 with 4,951 tests and 127/127 modules green. Focused chat, integration, owner, lifecycle, security, formatting, documentation, manifest, and `verify.sh quick` results are also green.

Verdict: PASS
