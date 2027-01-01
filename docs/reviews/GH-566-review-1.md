# GH-566 Review — Round 1

## Review scope

Reviewed the complete uncommitted change set against `9e1a1a0`: the modifications to `vibe_chat.py`, `test_assistant_integration.py`, the living documentation and manifest, plus the untracked `docs/features/GH-566.md`. No files were modified and no tests were run by this reviewer.

## Satisfied criteria

- **Root cause and normal-path fix:** `src/vibe/vibe_chat.py:2227-2283` performs `Popen` on the persistent `vibe-chat-spawn` thread and waits for its result. This addresses the parent-thread lifetime mismatch instead of removing `--die-with-parent`.
- **Preserved contracts:** The environment snapshot, injected `popen`, argv and Popen kwargs remain intact at `src/vibe/vibe_chat.py:2260-2277`; spawn exceptions are re-raised at lines 2281-2282. `start_job` still records the PID/tree and persists the running job only after spawning (`2454-2495`), and starts monitor/watchdog threads afterward (`2516-2518`). Existing start-failure, job-token, ordering and persistence assertions were not weakened.
- **Regression quality:** `tests/unit/test_assistant_integration.py:1384-1422` waits until the fake sandboxed child is ready, terminates and joins the starting thread, and only then releases the child. It asserts both successful completion and the actual reply. The supplied before/after evidence shows the exact original `job.exit`/`-9` failure before the fix and success afterward; this is a genuine behavioral regression test, not merely an implementation-shape assertion.
- **Documentation and manifest:** The living documentation and delivery record describe the normal request-thread fix and serialized-spawn limitation. The manifest diff updates the sole changed file covered by its file inventory, `src/vibe/vibe_chat.py`, and lists all package files in the GH-566 entry.

## Supplied verification

Not rerun independently: the focused integration, chat and sandbox suites, quick gate, manifest/syntax/secrets checks, and final unflagged `bash scripts/verify.sh full` are all reported green. The supplied full result is 4,972 tests, 127/127 modules, exit 0. The reported pre-existing `ResourceWarning` was reproduced on the untouched baseline and is not attributed to this change.

## Blocker

- **Medium — fork recovery is incomplete; fork safety is NOT VERIFIED.**
  **Locations:** `src/vibe/vibe_chat.py:2208-2210`, `2238-2250`, `2278-2280`; `docs/features/GH-566.md:54-56`.
  After `fork()`, only the calling thread survives. Although `_spawn_worker()` can create a replacement thread, the inherited `_SPAWN_QUEUE` and `_SPAWN_WORKER_LOCK` are not reset. A fork while another thread holds either lock can leave the child permanently blocked, including in the unbounded `request.done.wait()`. Additionally, already queued `_SpawnRequest` objects survive the fork and can be executed by the replacement worker in the child, potentially spawning duplicate jobs whose original callers no longer exist. Merely checking `Thread.is_alive()` does not make this handoff fork-safe, while the delivery record explicitly mentions fork recreation. No production fork-and-continue caller was found in the repository, which limits current exposure but does not establish the requested fork safety.
  **Required correction:** add an `os.register_at_fork(..., after_in_child=...)` reset that replaces the queue, worker reference and worker lock before any replacement worker can consume inherited state, and add a focused regression covering queued/contended state across fork. If fork-and-continue is explicitly outside the supported contract instead, remove the fork-recreation claim and document that limitation rather than implying safe recovery.

Verdict: CHANGES REQUIRED
