# GH-571 Independent Review — Round 1

## Change set and evidence

Reviewed the complete uncommitted workspace change set against starting commit `5b6572c`: the eleven modified production, test, and documentation files plus new `docs/features/GH-571.md`. The ticket, `SPEC.md`, R-0/GH-568 decisions, lifecycle ADR, and applicable project rules were also inspected. No files were modified and no tests were run during this read-only review.

Supplied verification includes focused chat/settings/integration/lifecycle/security tests, manifest and documentation checks, and `verify.sh quick` Exit 0. The supplied authorized `full` run exited 7 solely for Ruff formatting; after the formatting-only correction, the affected check, 140 focused tests, and `quick` were green. A final full run was not repeated, consistent with the supplied narrow-change rule, so there is no final full-green result.

## Acceptance criteria

| Ticket criterion | Implementation and verification evidence | Assessment |
|---|---|---|
| Load all historical job formats into the new schema | `_migrate_job_record()` at `src/vibe/vibe_chat.py:457-495`; `ChatJobSchemaMigrationTest.test_loading_historical_job_formats_yields_schema_version_2` at `tests/unit/test_chat.py:5067-5291` covers GH-472, GH-473, GH-474 `agent_tree` object/null, GH-476/v1, explicit v1, and partial input. Writer exact-field coverage is at `:2553-2593` and `:5319-5355`. Supplied `test_chat`: 105 OK/1 skip. | Supported for the enumerated historical formats. Unsupported-version write handling has a separate Medium finding below. |
| At most one decision path per transition-table state | `_reconcile_orphan()` has one lock/agent gate at `src/vibe/vibe_chat.py:890-917`; T9/T15 and lock/agent/terminal cases are exercised at `tests/unit/test_chat.py:4398-4635`. | The code shape is supported, but real replacement-dashboard recovery is blocked by the High finding below. |
| Deterministic two-dashboard or lock-conflict test | `PrepareRuntimeOwnerTest.test_runtime_lock_conflict_blocks_binding_without_pid_heuristics` at `tests/unit/test_settings.py:2256-2313` checks conflict refusal, binding preservation, and takeover. Existing real-dashboard conflict/crash/graceful-stop tests are in `tests/unit/test_lifecycle.py:1451-1554`. Supplied results: owner/token tests 6 OK and `DashboardOwnerTest` 3 OK. | Supported where `flock` works. The no-`fcntl` path is a Medium finding. |

The exact-schema assertion was strengthened rather than weakened. Orphan fixtures generally release the lock for dead-owner cases, and the foreign-lock-holder test is synchronized through a `LOCKED` handshake. However, manually releasing the lock in unit fixtures does not represent an actual restarted dashboard, which leaves the High finding uncovered.

## Findings

### High

1. **The replacement dashboard’s own lock prevents all orphan recovery after a crash or restart.**  
   **Locations:** `src/vibe/vibe_storage.py:548-558`, `src/vibe/vibe_chat.py:902-906`, `src/vibe/vibe_web.py:5170-5179`; misleading coverage at `tests/unit/test_chat.py:3968-3980`, `:4257-4272`, and `:4398-4453`.  
   **Consequence:** `prepare_runtime()` acquires `runtime.lock` before the server accepts requests. `held_lock_active()` then returns `True` immediately for that same process’s registry entry. Consequently, every persisted `running` record returns unchanged before agent liveness is checked. After dashboard A crashes and dashboard B starts, B holds the new lock, so A’s dead-agent job remains `running` and continues blocking replacement starts. The same cycle repeats on subsequent dashboard restarts; there is no startup reconciliation call elsewhere.  
   **Required correction:** Reconcile orphans during startup while the predecessor’s lock is free and before acquiring the replacement lock, or explicitly distinguish a foreign-held lock from the replacement process’s own newly acquired lock while retaining one decision path. Add a real two-process crash/restart test with a persisted running job and dead agent; the replacement dashboard must hold its runtime lock, observe `error`/`job.failed`, and permit a higher-generation start. The existing terminal-only restart test at `tests/unit/test_chat.py:5945-5995` does not cover this.

### Medium

2. **Without `fcntl`, ownership fails open and the previous dashboard-refusal protection is lost.**  
   **Locations:** `src/vibe/vibe_storage.py:493-502` and `:559-560`; `src/vibe/vibe_web.py:198-246`.  
   **Consequence:** On Windows or other platforms without `fcntl`, every process receives a registered placeholder and `acquire_held_lock()` returns `True`, even when another dashboard owns the runtime. `held_lock_active()` reports foreign placeholders as inactive. Since `prepare_runtime()` no longer checks `active_web_owner()`, a second direct dashboard can overwrite `web.token`, `web.instance`, and `web.owner`, violating R-0’s exactly-one-dashboard decision and regressing the previous guard. Orphan reconciliation can also treat a live foreign dashboard as lock-free. The new conflict test has no no-`fcntl` case and would not provide the asserted refusal on such a platform. Documenting best-effort behavior does not preserve the binding contract.  
   **Required correction:** Implement a platform lock, retain the existing live-owner/health refusal as a fallback specifically for dashboard conflicts, or fail closed when exclusive ownership cannot be established. Add a deterministic simulated `fcntl=None` conflict test proving that a second dashboard cannot alter the binding.

3. **Unsupported schema versions are treated as missing files, allowing overwrite and generation reset.**  
   **Locations:** `src/vibe/vibe_chat.py:468-473`, `:529-533`, `:559-568`, `:957-964`, and `:1807-1811`; read-only test at `tests/unit/test_chat.py:5293-5317`.  
   **Consequence:** For a valid JSON job file with `schema_version=999`, `_read_job()` returns `None`. `_next_generation()` therefore derives generation 1 rather than preserving the existing generation, and `_persist_record()` sees no current record and permits the write. `start_job()` can spawn before this write, so an older/downgraded dashboard can overwrite a newer-schema job file, lose its state, reset ordering information, and potentially start alongside a job represented by that file. The test verifies only that reads return `None`; it does not verify write refusal or file preservation.  
   **Required correction:** Distinguish an existing unsupported/invalid record from a missing job. Refuse the start/write and preserve the original file rather than converting it to generation zero/no job. Add a future-version running-record test asserting no spawn, no overwrite, and no generation reset.

### Minor / optional suggestion

4. **Huge JSON integers can still escape migration as `OverflowError`.**  
   **Location:** `src/vibe/vibe_chat.py:413-423`, used by migration at `:484-487` and `:493`.  
   **Consequence:** `float()` on a sufficiently large JSON integer raises `OverflowError`, which `_timestamp_value()` does not catch. A malformed or partial job file can therefore make `_read_job()`/`job_view()` raise instead of receiving the documented safe numeric default. This is non-blocking relative to the findings above.  
   **Suggestion:** Catch `OverflowError` alongside `TypeError`/`ValueError` and add a huge-integer case for `ended`, `started`, and `progress.at`.

## Documentation, scope, and supplied checks

The ADR, living support-chat documentation, known-issues entry, GH-571 feature record, and feature README consistently record schema v2, one migration, the single-dashboard/no-lease decision, and the intended orphan rule. The manifest contains the GH-571 package entry and refreshed production-file hashes; supplied `check-import-manifest` reports 143 files OK and post-fix `verify.sh quick` Exit 0. No unrelated change-set files were found. These documentation and manifest positives do not resolve the behavioral findings above.

Verdict: CHANGES REQUIRED
