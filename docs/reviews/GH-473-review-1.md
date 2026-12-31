## Review scope

Reviewed the complete working-tree change set on `feature/korbat/gh-473` against start commit `210c031`: eight modified files plus the untracked `docs/features/GH-473.md`. No commits exist after the start commit. I also inspected the relevant API, production launcher, locking/persistence, cancellation, and localization call paths. No files were changed and no tests were run.

## Supported criteria and evidence

- **Timeout backend mechanics:** `src/vibe/vibe_chat.py` preserves the 300-second default and watchdog, validates environment values as positive and finite, implements argument > env > default precedence, records `timeout_source`, and retains `error`/`job.timeout` with `params={"seconds": ...}`. Unit tests exercise invalid values, precedence, enforcement, legacy records, and a scaled longer-than-default run. Production-launcher coverage remains open under finding 1.
- **Progress and normal-path UI:** Valid string tool names are normalized and persisted under `JOBS_LOCK`; the public serializers reduce progress to `tool`/`at`. The UI shows localized last-tool and elapsed-time text, refreshes it each second, and provides a localized cancel button. Supplied browser tests cover German/English, browser reload, elapsed-time updates, and successful cancellation of a locally owned job. Exceptions are findings 2 and 3.
- **Optional continue-after-timeout:** Not implemented, which is permitted; the scope decision and retained protective abort are documented.
- **Documentation:** Living documentation, feature index, feature record, and program-file sizes/hashes are present. The required manifest work-package entry is missing (finding 4).

## Blockers

1. **Medium — The production dashboard launcher does not explicitly propagate `VIBE_CHAT_TIMEOUT`.**  
   **Locations:** `src/vibe/vibe_cli.py:2531-2561`, `src/vibe/vibe_tmux.py:143-156`; tests bypass this path at `tests/browser/test_chat_ui.py:200-203` and through direct `start_job` calls.  
   **Impact:** The production `vibe ui start` path exports path variables and passes selected variables with tmux `-e`, but never exports or passes `VIBE_CHAT_TIMEOUT`. With an already running tmux server, the new dashboard process is not guaranteed to inherit the caller’s custom variable, so the documented configuration can silently remain at 300 seconds. The supplied tests prove only direct-process behavior, not the real launcher path; the configured-long-job acceptance is therefore **NOT VERIFIED** end to end.  
   **Required fix:** Explicitly propagate the variable into the dashboard session, with correct quoting, and add launcher-level coverage—including an already running tmux server—that observes the value received by the dashboard.

2. **Medium — The UI offers cancellation for recovered jobs that the backend cannot cancel, and silently ignores the rejection.**  
   **Locations:** `bin/web/nova-chat.js:363-367,621-636`, `src/vibe/vibe_chat.py:1231-1244`, `docs/features/current/support-chat.md:223-236,298-304`.  
   **Impact:** The button is shown solely from `job.state === 'running'`, including a persisted running job loaded after a dashboard restart. `cancel_job` only searches the current process’s `JOBS` map and returns `None` for such a job. The POST then returns `ok:false`/`chat.no_job`, but `chatCancelCurrent` does not check `data.ok`, reloads, and leaves the running job and button in place without a useful error. This contradicts the new statement that every running job “can always be cancelled” and the ticket’s anytime-cancel emphasis. Same-process browser reload works; recovered-process cancellation is **NOT VERIFIED**.  
   **Required fix:** Expose whether the current process can cancel the job and make the UI/API handle that capability and `ok:false` explicitly. Provide a safe recovered-job cancellation path or obtain an explicit scope exception for the existing ownership limitation; correct the “always” documentation and add restart/recovered-job coverage.

3. **Medium — Non-string tool fields can copy sensitive structured data into public progress.**  
   **Location:** `src/vibe/vibe_chat.py:908-929`.  
   **Impact:** `_tool_progress_name` applies `str(...)` to arbitrary JSON values from `part.tool` or `part.name`. For an unexpected event such as `part.tool = {"input": {"command": "SECRET"}}`, the serialized dictionary becomes the public tool name. Up to 80 characters can then be persisted in the job file, returned by `_public`/`job_view`, and displayed in the UI, contrary to the absolute no-arguments/no-input guarantee. `_progress_value` does not protect against this because the value has already been converted to a string. Existing tests cover valid string names and secrets in separate argument fields only.  
   **Required fix:** Accept only actual strings as tool names and use `?` for objects, arrays, and other non-string values. Add a regression case with nested sentinel data in `part.tool`/`part.name` and assert its absence from public and persisted progress.

4. **Medium — The required GH-473 manifest work-package entry is absent.**  
   **Locations:** `docs/import-manifest.json:2` onward; `docs/features/GH-473.md:88`.  
   **Impact:** The project rules require a same-package `aenderungen` entry explaining what changed and why before the final quick check. Only byte counts and hashes were updated; delegating the entry to the orchestrator leaves the current change set non-compliant. The supplied green manifest check does not close this gap because `scripts/check-import-manifest.py:78-144` validates `files`, not `aenderungen`.  
   **Required fix:** Add the GH-473 entry with the package files, date, and substantive rationale, including the review record when saved, then rerun the affected manifest/quick check after all corrections.

## Supplied verification — not reproduced by this review

The orchestrator supplied successful red/green test-first evidence; focused unit runs of 75, 14, and 17 tests; 22 browser tests; `verify.sh full` exit 0 with 4830 tests and no failed modules; and `quick`/`package` exit 0. These results support the covered normal paths but do not exercise the launcher, recovered-job cancellation, malformed tool-field types, or manifest `aenderungen` requirements above.

## Optional suggestion

- **Minor:** Use `progress.at` to display time since the last tool or a stale-progress indication. Elapsed time since job start increases for both active and hung jobs, so it is not itself a heartbeat; the current display meets the ticket’s literal last-tool/elapsed-time example but only weakly supports the broader diagnostic goal.

Verdict: CHANGES REQUIRED
