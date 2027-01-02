# ADR: Chat job lifecycle — state model and operating assumptions

- **Status:** Accepted
- **Date:** 2027-01-01
- **Ticket:** GH-568 (R-0 — Architekturentscheidung: Zustandsmodell und Betriebsannahmen)
- **Scope:** Binds the support-chat job lifecycle implemented in
  `src/vibe/vibe_chat.py` by GH-472, GH-473, GH-474, GH-475, GH-476, GH-477,
  GH-566 and GH-569–GH-572, and the follow-up work packages R1–R6. This ADR
  changes no code.
- **Authority:** [SPEC.md](../../SPEC.md); living documentation
  [Support chat](../features/current/support-chat.md) and
  [Security, permissions, and sandbox](../features/current/security-sandbox.md).
- **Maintainer approval:** The maintainer confirmed all four decisions below
  in GH-568 (question `q20ea203950ea`, answer
  `A: Alle vier Punkte wie vorgeschlagen bestätigen`).

Decisions are stated explicitly in the form **Decision (Entscheidung): X**.
No decision in this ADR is left open, tentative or optional.

## Context

GH-472 (persisted job state), GH-473 (timeout, progress, cancel), GH-474
(process-tree stop), GH-475 (UI polling) and the follow-up packages GH-476
(lifecycle audit), GH-477 (question origin) and GH-566 (persistent spawn
thread) built the support-chat job lifecycle incrementally. Several
architectural choices stayed implicit in the code: whether a timed-out job may
continue, whether more than one dashboard may share a runtime, how binding the
sandbox is, and whether the timeout is measured from start or per activity.
GH-474 also showed the cost of the userspace `/proc` process-tree tracker: it
is large and still cannot guarantee that a process which leaves the captured
tree and clears its environment is found.

This ADR fixes the operating assumptions and the state model once, so that
later changes can be checked against one binding table instead of re-deciding
the same questions.

## Decisions

### D1 — Timeout ends the job; there is no reattach

**Decision (Entscheidung):** When a chat job reaches its timeout, the job is stopped and ends
as `error` with code `job.timeout`. A timed-out job is never resumed,
reattached or continued; the GH-473 decision not to implement "continue after
timeout" is confirmed and remains binding.

The stored opencode session (`session` field, also persisted in the chat
session file) lets a **new** job continue the conversation, but it is a new
job with a new ID and a new generation. It is not a reattach of the old job.

Consequences:

- The timeout path runs the same confirmed leader stop as cancel (with kernel
  PID-namespace termination on the sandbox path). Only after the leader's exit
  is confirmed does the job become `error`/`job.timeout`; if confirmation
  fails, the job stays on the `stop_failed` path (see state model) and blocks a
  replacement start instead of claiming a terminal state.
- Late text, tool, progress and session events after the stop was requested
  are discarded and never reach the transcript, the job file or a terminal
  state.
- The UI never offers a resume action for an ended job; the user starts a new
  job.
- Auditing records exactly one terminal `job_end` with `state="error"`,
  `code="job.timeout"` once the stop is confirmed.

### D2 — Exactly one dashboard per runtime (lock); ownership is crash recovery only

**Decision (Entscheidung):** Exactly one dashboard process is supported and allowed per
runtime directory. This is enforced by the process-lifetime runtime lock
(`vibe_web.prepare_runtime()`, `<runtime>/runtime.lock` via exclusive
non-blocking `flock` in `vibe_storage`, GH-571): a second dashboard for the
same runtime is refused before it can change the token, instance or owner
binding. `web.lock` remains a short critical section for owner-file updates
and `web.owner` carries display metadata used in the refusal message; a dead
owner is taken over because the kernel releases its `flock`. The job ownership
fields (`owner_pid`, `owner_instance`) do **not** implement a multi-dashboard
ownership model and do not decide orphan reconciliation. They identify the
process image that started a job as metadata and limit cancellation to the
owning process.

Consequences:

- A second dashboard for the same runtime is rejected with the existing
  "Dashboard läuft bereits" message using `web.owner` fields with fallbacks
  (`?`, configured bind/port); concurrent dashboards would need a separate
  runtime directory. Without `fcntl`/`flock` the dashboard conflict falls back
  to the previous live-owner check (`active_web_owner(..., ignore_pid=...)`)
  before modifying token, instance or owner, so the binding is still refused.
- A restarted or fresh process can read persisted terminal states and
  reconcile an orphaned `running` record (to `error`/`job.failed`) only when no
  **foreign** process holds the runtime lock, no matching local job exists and
  the agent leader/group is confirmed gone; otherwise the record stays
  `running` and blocks replacement. The replacement dashboard's own newly
  acquired lock does **not** protect a non-local old record, so crash/restart
  recovery works in the two-process cycle. `owner_pid` and `owner_instance` are
  metadata, not part of that decision. Without `fcntl` lock ownership cannot be
  determined and orphan reconciliation fails closed (no automatic
  reconciliation).
- Live progress, polling and cancellation belong to the owning dashboard
  (`can_cancel` is true only for a locally owned `running` job). A recovered
  `running` job of another or older process is not cancellable from another
  dashboard; `POST /api/chat` rejects it with `chat.job_not_cancellable`.
- The per-session start lock still serializes concurrent starts from threads
  or non-dashboard processes sharing a runtime. This is a safety guard, not
  support for parallel dashboards.
- Tests that exercise persistence across processes must use restart or a
  fresh reader on the same runtime, or separate runtimes per dashboard. The
  remaining limitation is recorded in
  [known issues](../known-issues.md).
- Supporting parallel dashboards later requires a separate ticket that
  changes this decision, the SPEC start-menu contract and the runtime lock;
  it would also have to define cross-process cancel, live ownership and a
  lease model.
- **R-3 implementation (GH-571):** the runtime lock is implemented with
  `vibe_storage.acquire_held_lock`/`held_lock_active`/`held_lock_foreign` on
  `<runtime>/runtime.lock`; `prepare_runtime()` acquires and holds it for the
  process lifetime and `release_runtime_owner()` releases it. The
  single-dashboard path was chosen per R-0 without a multi-dashboard lease;
  parallel dashboards remain a separate decision. Orphan reconciliation uses
  the foreign-lock check plus local-job protection, not this process's own
  registry entry, so a replacement dashboard recovers dead jobs while its own
  freshly held lock remains in place.

### D3 — Sandbox (`bwrap`) is optional with best-effort semantics

**Decision (Entscheidung):** The bubblewrap sandbox is **not mandatory** for chat jobs. The
supported mode is an optional sandbox with **best-effort semantics**,
controlled by `VIBE_ASSISTANT_SANDBOX`:

- `auto` (default): wrap the job in the assistant sandbox when `bwrap` is
  available; otherwise run the job unsandboxed.
- `on`: require the sandbox; if `bwrap` is missing or the sandbox cannot be
  built, the start fails closed as `error`/`job.failed` with a sandbox `deny`
  audit entry and no process is spawned.
- `off`: run the job unsandboxed.

"Best effort" means: availability depends on the platform (`bwrap` is
Linux-only); when active, the sandbox is a write boundary (read-only
installation, project metadata, host directories; writable runtime, assistant
work directory and existing project ticket stores) with network shared by
default (`VIBE_ASSISTANT_NETWORK=isolated` adds `--unshare-net`), not full
isolation. Reads and network are not restricted; atomic replacement, `0600`
modes and file locks depend on filesystem support (best effort on FUSE/NTFS);
stop confirmation is the leader's `wait()` plus, when the job has its own POSIX
process group, an empty process group (`killpg(pgid, 0)` returns `ESRCH`,
reaping adopted zombies first) and can remain unconfirmed (`stop_failed`).
On the sandbox path the `bwrap` PID namespace cleans up remaining processes
when the leader dies. Without the sandbox there is no PID namespace; since
`GH-570` (R-2 variant B) the job runs in its own process group, cancel/timeout
signal leader handle and process group with SIGTERM/SIGKILL escalation, and
the dashboard process is a best-effort Linux child subreaper
(`PR_SET_CHILD_SUBREAPER`) that collects and reaps adopted orphans after the
leader ends. Descendants with their own session or process group remain an
explicit boundary, and proving that no process survives is a non-goal.

Consequences:

- Vibe works on platforms without `bwrap` and does not block chat jobs on a
  missing sandbox in the default mode; the dashboard reports the missing
  write boundary separately.
- The audit log records `sandbox` `allow` only when the sandbox actually wraps
  the job, and `deny` for an explicitly enabled sandbox that fails closed.
- Security guarantees are conditional; callers must not treat the sandbox as
  mandatory containment. The fail-closed `on` mode is the opt-in for strict
  deployments.
- Follow-up R-1 (`GH-569`) replaces the userspace `/proc` process-tree tracker
  on the sandbox path with leader-based stop and kernel PID-namespace
  termination: SIGTERM/SIGKILL to the `bwrap` leader through its handle,
  confirmation via the leader's `wait()`, no pidfd enumeration, no
  `/proc/<pid>/environ` token scan, no job token and no persisted `agent_tree`
  field.
- Follow-up R-2 (`GH-570`) implements the unsandboxed fallback (variant B):
  the job's own POSIX process group receives SIGTERM/SIGKILL in addition to
  the leader handle, a stop becomes terminal only after leader exit and an
  empty group are confirmed (including reaping adopted zombies), and the
  dashboard process enables `PR_SET_CHILD_SUBREAPER` at startup to collect and
  terminate adopted orphans best effort without touching baseline children or
  Popen children of other active jobs. Descendants with their own session are
  an explicit boundary; an optional `systemd-run --scope`/cgroup stop is
  deliberately not implemented (no new dependency), and proving that no
  process survives remains a non-goal.

### D4 — Timeout is a total limit from job start, not an idle timeout

**Decision (Entscheidung):** The job timeout is a single total limit measured from job start
(`started + timeout`); it is not an idle timeout. Progress, tool events and
other output never extend or reset it.

The limit is `VIBE_CHAT_TIMEOUT` (or an explicit `start_job(...,
timeout=...)` argument) with precedence argument > valid environment >
default `300` seconds. For `VIBE_CHAT_TIMEOUT`, only positive, finite numbers
are valid; invalid values are ignored and fall back to the safe default. An
explicit argument is converted with `max(0.05, float(timeout))` and is not
range-filtered beyond that conversion; a non-numeric explicit value raises
`ValueError` before job creation.

Consequences:

- A long-running job that keeps producing progress still ends at the total
  limit; it is ended and not continued (D1).
- There is no UI setting and no per-activity timeout; configuration is
  environment/argument based.
- The single lifecycle thread checks `started + timeout` and starts the same
  stop path as cancel.

## State model

### Logical states

The lifecycle has six logical states:

| State | Meaning | Persisted projection in `chat/jobs/<sid>.json` | Terminal |
| --- | --- | --- | --- |
| `running` | Process started, no stop requested or a natural end is waiting for confirmed leader exit. | `state="running"`, `stop_reason=""`, `code` not `job.stop_failed` | no |
| `stopping` | A stop (`cancel` or `timeout`) was recorded and its execution/confirmation is in progress in the owning process. | `state="running"`, `stop_reason="cancel"\|"timeout"`, `code=""`, `message=""`, `params={}` (successful acquisition clears stale stop-failure fields, including on a T13 retry) | no |
| `stop_failed` | A stop was requested but could not be confirmed or persisted; the leader may still be alive. Blocks replacement. | `state="running"`, `code="job.stop_failed"`, `params={"reason": …}`; `stop_reason` is `cancel`/`timeout` only for a persisted, signaled stop that failed confirmation, `""` when stop persistence failed before any signal (a failed retry restores the previous reason) | no |
| `done` | Natural completion: exit code 0, no stream error, no stop pending, leader exited. | `state="done"`, `code=""` | yes |
| `error` | Start failure, non-zero exit (`job.exit`), stream failure (`job.failed`), confirmed timeout (`job.timeout`), lifecycle fail-closed (`job.failed`) or orphan reconciliation (`job.failed`). | `state="error"`, `code` set | yes |
| `cancelled` | Cancel requested and leader stop confirmed (including delayed confirmation of a previously failed cancel stop). | `state="cancelled"`, `code="job.cancelled"` | yes |

`stopping` and `stop_failed` are logical states of the running job. The job
file and public view keep `state="running"` for both because the persisted
`state` field is the compatibility projection used by readers and the UI; the
stop state is derived from `stop_reason` and `code`/`params`.

**Derived public status (`GH-574`, R-6):** the public job view returned by
`_public` additionally exposes the read-only logical field `status` with one of
`running`, `stopping`, `stop_failed`, `done`, `error` or `cancelled`. It is
derived from the job state: local `stopping`/`stop_failed` map directly; a
`running` job with `code="job.stop_failed"` is `stop_failed`, a `running` job
with non-empty `stop_reason` (`cancel`/`timeout`) and no `job.stop_failed` code
is `stopping`, otherwise `running`; `done`/`error`/`cancelled` map directly
(an `error` with preserved `stop_reason` stays `error`). Any empty, missing or
unknown raw `state` normalizes to public `status="error"` while the
compatibility `state` field preserves the raw persisted value unchanged;
`can_cancel` stays `false` for non-active and unknown records. The persisted
schema, the `state` compatibility projection (`running` for
`stopping`/`stop_failed`) and `can_cancel` are unchanged. The UI binds
`data-state`, its localized status text, button availability and its polling
contract (session GETs only in `running`/`stopping`, then exactly one
completion refresh; no periodic polls for terminal/`stop_failed` jobs) to this
`status` field (R-6, `GH-574`). Older payloads without a valid `status` use the
same derivation from `state`/`code`/`stop_reason` and normalize an empty or
unknown state (when a job object exists) to `error`, showing the code-based
localized error text or fallback `Fehler`/`Error`, with cancel hidden and send
enabled.

**Job status fields (`GH-572`):** The owning job dict has exactly one logical
status variable `state` with the six values `running`, `stopping`,
`stop_failed`, `done`, `error`, `cancelled`, plus `stop_reason` (`""`,
`cancel`, `timeout`). The persisted projection fields `code`, `message` and
`params` remain as before. Compared with `ec77a7d`, which carried the separate
status fields `cancelled`, `cancel_pending`, `stop_reason`, `stop_active`,
`stop_persist_failed`, `stop_token`, `stop_tracker` and `job_token`, the count
is reduced to `state` + `stop_reason`; none of those removed fields or
additional boolean status flags exist. `stop_event` is the process-local
`threading.Event` waking the single lifecycle thread, and `stop_done` is a
fresh `threading.Event` created for each successful `_acquire_stop` attempt so
a waiting `cancel_job` waits only for its own attempt and an old attempt can
never notify a newer one. `lifecycle` is the ordinary process-local handle to
the lifecycle thread: set under `JOBS_LOCK` when the thread is created/started
and cleared under `JOBS_LOCK` on start failure or in the lifecycle thread's
`finally` block. There is no `await_exit` boolean and no other stop
coordination flag; these handles/events are not status fields and are never
persisted.

On the normal terminal transitions (`_finish`, T6–T8/T10/T11/T16/T17/T18) the
writer clears `stop_reason` to `""`; T2 writes `""`, while the orphan
reconciliation rows T9/T15 may preserve a read `stop_reason` (T15). A
successful stop acquisition clears stale stop-failure fields (`code=""`,
`message=""`, `params={}`) so the persisted `stopping` projection is
unambiguous; stop persistence failure restores the previous `stop_reason`
(`""` for a fresh stop, the previous reason for a failed retry) while
`code`/`message`/`params` keep or restore the blocking `job.stop_failed`
state; only a non-empty `stop_reason` marks a
persisted/signaled failed stop that may finalize automatically on a later
confirmed leader exit. There is no persisted `agent_tree` field (`GH-569`).

Each job has one lifecycle thread (`_lifecycle`). It reads stream events in
bounded batches/chunks per call (bounded queued items, chunks/bytes and a
practical maximum line size measured in UTF-8 bytes excluding at most one
trailing LF and then at most one trailing CR — CRLF and LF terminators are
excluded, additional CRs count — without discarding earlier valid lines), so
timeout and cancel state checks run between batches; it waits with
`threading.Event.wait(timeout)` on the stop event, the timeout deadline and
process-end polling, and executes an acquired stop. Real Popen pipes are read
directly by the lifecycle thread with `select`/`os.read`; non-descriptor line
iterators use a pump helper with a bounded queue (`STREAM_QUEUE_MAX = 100`),
timed bounded puts and a stop event so the pump exits promptly on consumer
close/error; a consumer-side oversized line sets stream error/EOF and closes
the pump. `_JobStream.close()` sets the pump stop event, and
`_lifecycle_loop` closes the stream in its `finally` on terminal/error/exit
paths so no producer keeps growing the queue. The former monitor, watchdog and
failed-stop watcher threads (`_monitor`, `_watchdog`, `_watch_failed_stop`)
are removed; a failed stop does not spawn a watcher. Unexpected lifecycle
exceptions and lifecycle start failures fail closed synchronously (T18/T19,
or T10/T11/T12 when entry state is `stopping`) and notify any waiting
`cancel_job`. Late text, session, progress and audit events after a stop
request are discarded at the single central gate `_event_gate` under
`JOBS_LOCK`.

### Allowed transitions

Each row is the only allowed transition for its code path. A transition that
is not listed (for example `done → cancelled` or `stopping → done`) is
forbidden.

| ID | From | To | Trigger / precondition | Code path (`src/vibe/vibe_chat.py`) | Persisted result |
| --- | --- | --- | --- | --- | --- |
| T1 | new | `running` | `start_job` accepted (session exists, no running job for the session), process spawned; initial record persisted. If persistence fails and the leader is not confirmed gone, the job stays locally `running` and blocking without a file and without a lifecycle thread (`lifecycle` handle remains `None`); a later `cancel_job` executes that stop synchronously instead of waiting for a nonexistent thread. If creating/starting the lifecycle thread fails after persistence, the fail-closed path T18/T19 runs and no non-usable handle remains. | `start_job` job creation + `_persist_job` (assigns the `lifecycle` handle under `JOBS_LOCK` only when the thread was created; clears it if starting fails); `_stop_confirmed` branch for unconfirmed persistence failure; `_fail_closed_lifecycle` | `state="running"`, `generation` assigned, `owner_pid`, `owner_instance`, `agent_pid`, `agent_pgid` written |
| T2 | new | `error` | `OSError`/`ValueError` from sandbox/argv or `_spawn` before a running state is published (includes explicit `on` sandbox without `bwrap`). Other spawn exceptions propagate unchanged and publish no job state. | `start_job` `except (OSError, ValueError)` branch (`job.failed`) | `state="error"`, `code="job.failed"`, `params={"detail": …}`, `ended` set |
| T3 | new | `error` | Initial `running` persistence fails and the spawned leader is confirmed gone. | `start_job` `if not persisted` + `_stop_confirmed` branch (`job.failed`) | `state="error"`, `code="job.failed"`, `params={"detail": "persist failed"}` |
| T4 | `running` | `stopping` | Stop requested by `cancel_job` or timeout expiry in `_lifecycle`; `_acquire_stop` records `stop_reason`, clears stale stop-failure fields (`code=""`, `message=""`, `params={}`) and persists the stop before any signal, then installs a fresh per-attempt `stop_done` event. | `_acquire_stop` → `_persist_job` (success) + fresh `stop_done` event | `state` projects to `"running"`, `stop_reason` set, `code=""`, `message=""`, `params={}` |
| T5 | `running` | `stop_failed` | `_acquire_stop` cannot persist the stop state before any signal. | `_acquire_stop` (`not persisted`) restores previous `stop_reason` (`""`) → `_stop_failed_fields_locked(attempt_reason)` | `state="running"`, `stop_reason=""`, `code="job.stop_failed"`, `params={"reason": attempted reason}` (local only if persistence failed; later leader exit does not auto-finalize) |
| T6 | `running` | `done` | Stream ended and leader exited via `poll()` with code 0, no stream error, no stop pending. | `_lifecycle` → `_finish(job, "done", "")` | `state="done"`, `code=""`, `ended` set |
| T7 | `running` | `error` | Stream ended and leader exited non-zero, no stream error, no stop pending. | `_lifecycle` → `_finish(..., code="job.exit", params={"code": …})` | `state="error"`, `code="job.exit"`, `ended` set |
| T8 | `running` | `error` | Stream error and leader exited, no stop pending. | `_lifecycle` → `_finish(..., code="job.failed", params={"detail": …})` | `state="error"`, `code="job.failed"`, `ended` set |
| T9 | `running` | `error` | Orphan reconciliation on read: persisted `running` record without `stop_reason`, no foreign process holds the runtime lock (`held_lock_foreign` false; without `fcntl` this is fail-closed true), no matching local job in `JOBS` (same session and job id), and agent leader/group confirmed gone (`_agent_alive` false). `_reconcile_orphan` computes a terminal record; write acceptance decides durability (see persistence-failure invariants). | `_reconcile_orphan` | If `_persist_record` accepts: `state="error"`, `code="job.failed"`, `params={"detail": "owner exited"}`, `ended` set written. If not accepted: the current readable record is returned unchanged (state depending on the file, typically the old blocking `running` record), or, if none is readable, the reconciled `error` record is returned for that read only (in-memory fallback, not persisted). |
| T10 | `stopping` | `cancelled` | Cancel stop confirmed: leader exit confirmed via `wait()`, stop reason is `cancel`. Also covers a lifecycle fail-closed entry whose state is already `stopping` with `stop_reason="cancel"` and confirmed leader stop. | `_lifecycle` → `_run_owned_stop("cancel", attempt_done)` → `_finish_stop("cancel")`; fail-closed entry `stopping` confirmed → `_fail_closed_lifecycle` → `_finish_stop("cancel")` | `state="cancelled"`, `code="job.cancelled"`, `stop_reason=""`, `ended` set |
| T11 | `stopping` | `error` | Timeout stop confirmed: leader exit confirmed via `wait()`, stop reason is `timeout`. Also covers a lifecycle fail-closed entry whose state is already `stopping` with `stop_reason="timeout"` and confirmed leader stop. | `_lifecycle` → `_run_owned_stop("timeout", attempt_done)` → `_finish_stop("timeout")`; fail-closed entry `stopping` confirmed → `_fail_closed_lifecycle` → `_finish_stop("timeout")` | `state="error"`, `code="job.timeout"`, `params={"seconds": …}`, `stop_reason=""`, `ended` set |
| T12 | `stopping` | `stop_failed` | Stop not confirmed (`_stop_confirmed` returns false: leader still alive after SIGTERM/SIGKILL and bounded wait). No watcher thread is started; the same lifecycle thread observes a later leader exit. Also covers a lifecycle fail-closed entry whose state is already `stopping` and whose stop remains unconfirmed (preserving `stop_reason`). | `_lifecycle` → `_run_owned_stop` failure → `_mark_stop_failed`; fail-closed entry `stopping` unconfirmed → `_fail_closed_lifecycle` → `_mark_stop_failed` | `state="running"`, `stop_reason` remains `cancel`/`timeout` (persisted/signaled), `code="job.stop_failed"`, `params={"reason": …}` |
| T13 | `stop_failed` | `stopping` | Retry/takeover: cancel takes over an inactive failed timeout stop (reason becomes `cancel`) or retries a failed cancel stop; `_acquire_stop` clears stale stop-failure fields, persists the stop before signals and installs a fresh per-attempt `stop_done` event. | `cancel_job` → `_acquire_stop` (success) + fresh `stop_done` | `state` projects to `"running"`, `stop_reason="cancel"`, `code=""`, `message=""`, `params={}` (derived public `status="stopping"`) |
| T14 | `stop_failed` | `stop_failed` | Retry/takeover cannot persist the stop state. | `_acquire_stop` (`not persisted`) restores the previous `stop_reason` (`cancel`/`timeout`/`""`) → `_stop_failed_fields_locked(previous or attempted reason)` | stays `state="running"`, `stop_reason` previous value, `code="job.stop_failed"`, `params={"reason": previous or attempted reason}`; a failed cancel retry of a signaled timeout restores `timeout` and leaves that earlier signaled attempt eligible for T17, code stays `job.stop_failed` until then |
| T15 | `stopping` / `stop_failed` | `error` | Orphan reconciliation on read: persisted `running` record with `stop_reason`, no foreign process holds the runtime lock (`held_lock_foreign` false; without `fcntl` fail-closed true), no matching local job in `JOBS`, and no live agent leader/group (`_agent_alive` false). `_reconcile_orphan` computes a terminal record; write acceptance decides durability. | `_reconcile_orphan` | If `_persist_record` accepts: `state="error"`, `code="job.failed"`, `params={"detail": "owner exited"}`, `ended` set written (the read `stop_reason` is preserved in that record). If not accepted: the current readable record is returned unchanged (state depending on the file, typically the old blocking `running` record), or, if none is readable, the reconciled `error` record is returned for that read only (in-memory fallback, not persisted). |
| T16 | `stop_failed` | `cancelled` | Delayed cancel-stop confirmation: `stop_reason="cancel"` (persisted/signaled failed stop), later leader exit and empty group confirmed (`_stop_complete`), no new signal. | `_lifecycle` → `_finish_stop("cancel", delayed=True)` | `state="cancelled"`, `code="job.cancelled"`, `stop_reason=""`, `ended` set |
| T17 | `stop_failed` | `error` | Delayed timeout-stop confirmation: `stop_reason="timeout"` (persisted/signaled failed stop, including a timed-out attempt whose later cancel retry failed persistence and restored `timeout`), later leader exit and empty group confirmed (`_stop_complete`), no new signal. A `stop_failed` with empty `stop_reason` (fresh persistence failed before signal) never takes this row. | `_lifecycle` → `_finish_stop("timeout", delayed=True)` | `state="error"`, `code="job.timeout"`, `params={"seconds": …}`, `stop_reason=""`, `ended` set |
| T18 | `running` / `stop_failed` | `error` | Lifecycle fail-closed with confirmed leader stop, entry state `running` or `stop_failed`: thread creation/start fails after initial persistence (T1) or `_lifecycle` catches an unexpected exception; `_fail_closed_lifecycle` stops the leader synchronously, retires the old handle/attempt, and finishes error/job.failed. An entry state `stopping` takes T10/T11 by its recorded reason instead. | `start_job` lifecycle creation/start catch or `_lifecycle` exception wrapper → `_fail_closed_lifecycle` → `_finish(..., from_states=(entry_state,))` where `entry_state` is `running` or `stop_failed` | `state="error"`, `code="job.failed"`, `params={"detail": "lifecycle start failed: … or lifecycle failed: …"}`, `stop_reason=""`, `ended` set |
| T19 | `running` / `stop_failed` | `stop_failed` | Lifecycle fail-closed without confirmed leader stop, entry state `running` or `stop_failed` (same triggers as T18); `lifecycle` handle becomes/remains `None`, previous `stop_reason` is preserved (may stay `""`) and the old/own attempt event is notified; a later cancel uses the synchronous no-thread fallback. An entry state `stopping` takes T12 instead. | `_fail_closed_lifecycle` (`_stop_confirmed` false) → `_stop_failed_fields_locked` | `state="running"`, `stop_reason` previous value, `code="job.stop_failed"`, `params={"reason": previous reason or phase}`; `lifecycle=None` |

### Diagram

```mermaid
stateDiagram-v2
    [*] --> running : T1 start
    [*] --> error : T2 start failure / T3 persist failure + confirmed stop
    running --> stopping : T4 stop request persisted
    running --> stop_failed : T5 stop persistence failed
    running --> done : T6 exit 0
    running --> error : T7 exit != 0 / T8 stream error / T9 orphan
    stopping --> cancelled : T10 cancel confirmed
    stopping --> error : T11 timeout confirmed
    stopping --> stop_failed : T12 stop unconfirmed
    stop_failed --> stopping : T13 retry/takeover
    stop_failed --> stop_failed : T14 retry persistence failed
    stopping --> error : T15 orphan with stop_reason
    stop_failed --> error : T15 orphan with stop_reason
    stop_failed --> cancelled : T16 delayed cancel exit
    stop_failed --> error : T17 delayed timeout exit
    running --> error : T18 lifecycle failure confirmed
    stop_failed --> error : T18 lifecycle failure confirmed
    running --> stop_failed : T19 lifecycle failure unconfirmed
    stop_failed --> stop_failed : T19 lifecycle failure unconfirmed
    done --> [*]
    error --> [*]
    cancelled --> [*]
```

### Invariants and code mapping

- **Single terminal writer:** `_finish` is the only function that sets
  `done`, `cancelled` or terminal `error` for a running job. It refuses any
  transition unless the state is `running` (natural completion), with
  `allow_pending=True` from `stopping`/`stop_failed` (confirmed or delayed
  stop), or with explicit `from_states` for the lifecycle fail-closed path
  (T18). A natural `done`/`job.exit`/stream `job.failed` is therefore
  impossible while `state` is not `running`.
- **All state mutation sites:** `job["state"]` is assigned only in
  `start_job` (creation as `running`, T1; direct `error` in T2/T3),
  `_acquire_stop` (`stopping`, T4/T13), `_stop_failed_fields_locked`
  (`stop_failed`, T5/T12/T14/T19), `_finish` (T6–T8, T10, T11, T16–T18),
  `_fail_closed_lifecycle` (entry `running`/`stop_failed` → T18/T19 as
  `_finish`/`_stop_failed_fields_locked`, entry `stopping` → T10/T11/T12 via
  `_finish_stop`/`_mark_stop_failed`) and `_reconcile_orphan` (T9, T15). Every
  one of these assignments maps to exactly one table row above.
- **One lifecycle thread and one central event gate:** `_lifecycle` is the
  single per-job thread; it reads stream events in bounded batches/chunks,
  polls process end, waits on the deadline and `stop_event` with
  `threading.Event.wait(timeout)`, and is the only caller of
  `_run_owned_stop` while the thread exists. Each successful `_acquire_stop`
  installs a fresh `stop_done` event; the lifecycle thread captures that event
  before executing the attempt and `_run_owned_stop` sets only its captured
  event, so an old failed attempt cannot release a newer retry's wait.
  `cancel_job` acquires the stop (`stopping`), captures its own `stop_done`
  event and waits on it; only when no usable lifecycle thread exists
  (`lifecycle is None`, e.g. the unpersisted locally blocking running job of
  T1 or a T19 fail-closed job) does it execute the owned stop synchronously
  itself. The `lifecycle` handle is set/cleared under `JOBS_LOCK`; it is never
  persisted. All text, session, progress and audit events pass through
  `_event_gate`, which discards them unless `state == "running"` under
  `JOBS_LOCK`.
- **Stop failure and delayed confirmation (`stop_reason`):** A failed stop
  leaves `state="stop_failed"` and does not retry signals automatically. Only
  a non-empty `stop_reason` (a persisted and signaled stop) permits the
  lifecycle thread to finalize a later confirmed leader exit without another
  signal: `cancel` takes T16, `timeout` takes T17. A persistence failure before
  any signal restores the previous `stop_reason`: a fresh stop gets `""` and
  never auto-finalizes; a failed cancel retry of an earlier signaled timeout
  restores `timeout`, and that earlier signaled attempt remains eligible for
  T17 (`error`/`job.timeout`) after the leader exit is confirmed, with the
  code staying `job.stop_failed` until then. A `stop_failed` with empty
  `stop_reason` requires an explicit cancel takeover (T13) or reconciliation.
- **Lifecycle fail-closed (T18/T19 for `running`/`stop_failed`, T10/T11/T12
  for `stopping`):** Lifecycle thread creation/start failure in `start_job`
  and unexpected exceptions in `_lifecycle` both run `_fail_closed_lifecycle`:
  stop the leader synchronously. For entry state `running` or `stop_failed`,
  a confirmed stop finishes terminal `error`/`job.failed` with lifecycle
  detail (T18) and an unconfirmed stop leaves blocking `stop_failed` with the
  previous `stop_reason` (T19). For entry state `stopping`, the recorded
  reason controls the outcome: confirmed `cancel` takes T10
  (`cancelled`/`job.cancelled`), confirmed `timeout` takes T11
  (`error`/`job.timeout`), and unconfirmed leaves T12 (`stop_failed` preserving
  `stop_reason`). Retirement is attempt-aware: the old attempt event is
  retained, state/reason/event are compared-and-set under `JOBS_LOCK` so an old
  outcome never overwrites or signals a newer cancel takeover, the old
  `lifecycle` handle is cleared atomically under `JOBS_LOCK` at retirement
  before a new acquisition can observe it, and a takeover acquired during
  fail-closed is completed so its `cancel_job` call returns a concrete
  `stop_failed`/terminal outcome (a subsequent cancel then uses the synchronous
  fallback). Only the old/own attempt event is signaled; no dead handle or
  stranded `stopping` state remains.
- **Binding lock order:** the module-head comment in `src/vibe/vibe_chat.py`
  documents the order: per-session start lock (`start_job`) before `JOBS_LOCK`
  before `STORE_LOCK` before per-session file locks (`vibe_storage.locked`).
  The spawn worker lock is only taken under the start lock and is never nested
  with `JOBS_LOCK` or `STORE_LOCK`. No path acquires an earlier lock while
  holding a later one.
- **Terminal states are final:** a new job replaces the job file only with a
  higher `generation`; an existing job never leaves `done`, `error` or
  `cancelled`.
- **Pending stop blocks natural end:** once `state` is `stopping` or
  `stop_failed`, the lifecycle thread cannot finish naturally with `done`,
  `job.exit` or stream `job.failed`.
- **Unconfirmed stop blocks replacement:** `stop_failed` stays `running` in
  the job file and `_running_job` rejects a new start for the session until a
  confirmed transition (T10, T11, T15–T18) or a new process image reconciles a
  verified leader-gone state.
- **Natural end waits for leader exit:** if the leader exit cannot be
  confirmed, the job stays `running` without a terminal state; there is no
  terminal row for it.
- **Cancel during an active stop** does not change the outcome of the
  running stop; cancel can only take over an inactive failed stop (T13).
- **Stop/start persistence failures:** a successful stop acquisition clears
  stale stop-failure `code`/`message`/`params` before persisting the
  `stopping` state (T4, T13); if that persistence fails, the acquisition
  restores the previous `stop_reason` (`""` for a fresh stop, previous reason
  for a retry) and keeps/restores the blocking `job.stop_failed`
  `code`/`message`/`params` with the attempted/relevant reason (T5, T14). A
  failed stop persistence before any signal or during stop execution results
  in `stop_failed` (T5, T12, T14). An initial-start persistence failure
  results in T3 when the stop is confirmed or in a locally blocking `running`
  job without a file when it is not (T1 note). On the stop paths
  (T4/T5/T12–T14) no signal is sent unless the stop state was persisted by
  `_acquire_stop`; the T3 fail-closed cleanup, the lifecycle fail-closed stop
  (T18/T19 for entry `running`/`stop_failed`, T10/T11/T12 for entry
  `stopping`), and the rejected-start cleanup after a spawn race signal only
  that freshly spawned process without mistaking an unpersisted stop for a
  persisted one.
- **Terminal persistence is best effort:** `_finish` sets the terminal state
  in memory and persists it best-effort. If that write is rejected or fails,
  the owning process still reports the terminal state locally while a fresh
  reader may see the last accepted persisted record. Only the file write is
  ordered by the generation rule; it does not turn a terminal transition back
  into a running state in the owner.
- **Orphan reconciliation fallback:** `_reconcile_orphan` computes the
  terminal `error`/`job.failed` record and calls `_persist_record`. If the
  write is accepted, the transition is durable (T9/T15). If it is not
  accepted (write failure or a newer persisted record), it re-reads the job
  file: a readable current record is returned unchanged (for example the old
  blocking `running` record, or a newer persisted record), and if the read
  yields `None` the already reconciled `error` record is returned for that
  read only. That fallback is
  an in-memory projection without a persisted write; the next read
  re-evaluates the file. `_effective_job`/`job_view` and `_running_job` observe
  the returned record.

## Job file schema

Path: `<runtime>/chat/jobs/<sid>.json` (owner-only, mode `0600` requested;
atomic replacement and file locking are best effort on FUSE/NTFS).

**Schema version:** Version 2 is the current format
(`JOB_SCHEMA_VERSION = 2`). Writers always persist `schema_version: 2` and
exactly the fields in the table below. A missing `schema_version` means legacy
version 1; an explicit `1` (historical) or `2` is accepted. Any other value or
type (including string, `0`, `999`, boolean or explicit `null`) is unreadable
for readers and treated as "no job", but an existing file with such an
unsupported/invalid schema is **preserved**: `start_job` refuses with
`ValueError` without spawning, and `_persist_record`/`_persist_job` return
`False` without overwriting it or resetting its generation. The single
migration/normalization function `_migrate_job_record(record, sid)` accepts all
historical and partial formats, applies the legacy defaults below, drops
unknown legacy fields such as `agent_tree`, normalizes invalid/non-finite
numeric values (NaN/inf and huge JSON integers/`OverflowError` -> 0; a valid
progress tool keeps `at=0`) and always returns exactly the version-2 fields.
`_read_job`, `_job_record` and `_persist_record` use this function;
`_persist_record` normalizes the candidate before ordering and writing.

Required means the current writer (`_job_record`/`_persist_record`) always
writes the field. Legacy defaults are what the migration substitutes for older
or partial files.

| Field | Type | Required | Legacy default | Meaning / allowed values |
| --- | --- | --- | --- | --- |
| `schema_version` | integer | yes (written) | `1` (implicit) | Current schema version is `2`; accepted input versions are missing (legacy v1), `1` and `2`. |
| `id` | string | yes | `""` | Job ID (`cj_` + 12 hex characters); identifies the job within the session. |
| `chat` | string | yes | session ID from the filename | Chat session ID (`c` + 12 hex characters); must match the file name. |
| `state` | string | yes | `""` | Persisted state projection: `running`, `done`, `error` or `cancelled`. `stopping`/`stop_failed` are derived from `stop_reason`/`code`. Empty, missing or unknown values are preserved in the compatibility field unchanged, treated as non-running and normalized to public `status="error"`. |
| `session` | string | yes | `""` | Captured opencode session ID; empty until captured; not overwritten after terminal or stop. |
| `message` | string | yes | `""` | Final or blocking status message (localized or fallback); empty for `done`. |
| `code` | string | yes | `""` | Stable code: `""`, `job.timeout`, `job.exit`, `job.failed`, `job.cancelled`, `job.stop_failed`. |
| `params` | object | yes (written) | `{}` | Code-specific parameters; non-object values fall back to `{}`. |
| `timeout` | number | yes | `0.0` | Total timeout in seconds (`max(0.05, …)` or env/default); non-numeric/invalid values count as `0.0` on read. |
| `timeout_source` | string | yes | `"default"` | `default`, `env` or `argument`; any other value reads as `default`. |
| `started` | number | yes | `0.0` | Epoch seconds at job start; invalid values count as `0.0`. |
| `ended` | number | yes | `0` | Epoch seconds at terminal transition; `0` while not terminal. Ordering uses numeric comparison; invalid values behave as `0`. |
| `generation` | integer | yes | `0` | Positive monotonic per-session generation; legacy/invalid values count as `0`; ordering uses it before `ended`. |
| `owner_pid` | integer | yes | `0` | Owning process PID (> 0) or `0` if unknown. |
| `owner_instance` | string | yes | `""` | Random ID per process image (new after `execv` with the same PID); empty means unknown owner. |
| `agent_pid` | integer | yes | `0` | Spawned leader PID, `0` if unavailable. |
| `agent_pgid` | integer | yes | `0` | Leader process group (POSIX), fallback PID, `0` if unavailable. |
| `progress` | object or `null` | yes (written) | `null` | `{"tool": <normalized string ≤ 80 chars>, "at": <epoch seconds>}`. A non-object value or a missing/non-string/empty `tool` reads as `null`; with a valid `tool`, a missing or invalid `at` becomes `0.0`. Tool arguments/results are never stored. |
| `stop_reason` | string | yes | `""` | `""`, `cancel` or `timeout`; any other value reads as `""`. Set before any stop signal; a failed stop persistence restores the previous value (`""` for a fresh stop, previous reason for a failed retry). `_finish` clears it to `""` on T6–T8/T10/T11/T16–T18; T15 orphan reconciliation preserves the read value, and T2/T3 start failures have `""`. Only a non-empty `stop_reason` in `stop_failed` marks a persisted/signaled failed stop that may take T16/T17 on a later confirmed leader exit. |

The former `agent_tree` field was dropped in `GH-569`; the schema-v2 migration
discards it as an unknown legacy field.

Process-local fields that are **never** written to the job file: `proc`,
`lifecycle` (ordinary handle to the created/started lifecycle thread, or
`None` when no usable lifecycle thread exists; assigned under `JOBS_LOCK` and
cleared under `JOBS_LOCK` on start failure or in the thread's `finally` block;
not a status field), `stop_event` (wake `threading.Event` for the lifecycle
thread), `stop_done` (fresh `threading.Event` for each successful stop
acquisition, waited on only by that attempt's `cancel_job`), `runtime`,
`child_baseline` (direct dashboard children captured before the spawn for
best-effort orphan collection) and the public view field `can_cancel`. The
former process-local status fields were removed in `GH-572`; only logical
`state` and `stop_reason` remain as job status, and no `await_exit` or other
stop-status boolean exists.

### Example (terminal timeout)

```json
{
 "schema_version": 2,
 "id": "cj_0123456789ab",
 "chat": "c0123456789ab",
 "state": "error",
 "session": "ses_example",
 "message": "Zeitüberschreitung: Der Agent hat nicht innerhalb von 300 Sekunden geantwortet.",
 "code": "job.timeout",
 "params": {"seconds": "300"},
 "timeout": 300.0,
 "timeout_source": "default",
 "started": 1798761600.0,
 "ended": 1798761900.0,
 "generation": 1,
 "owner_pid": 1234,
 "owner_instance": "5f0c…",
 "agent_pid": 1250,
 "agent_pgid": 1250,
 "progress": {"tool": "read", "at": 1798761650.0},
 "stop_reason": ""
}
```

### Read/write rules

- **Ordered writes:** Start lock (`start_job`) → `JOBS_LOCK` → `STORE_LOCK`
  → the per-session write lock requested via
  `vibe_storage.locked(<sid>.write.lock)` (a logical path hashed into
  `vibe_storage`'s central lock directory, not a file inside `chat/jobs`) and
  the session file lock. The spawn worker lock is only taken under the start
  lock and never together with `JOBS_LOCK`/`STORE_LOCK`. If the existing file has an unsupported/invalid schema,
  `_persist_record` returns `False` inside the lock without modifying it. The
  candidate is normalized to schema version 2 before the ordering comparison
  and write. It replaces the current file only if it has a higher
  `generation`, or the same generation, the same job ID and an `ended`
  timestamp not older than the current one. A delayed older writer cannot
  overwrite a newer record.
- **Serialized starts:** `vibe_storage.locked(<sid>.start.lock)` (same
  central lock directory) is held across the running-state check, generation
  assignment, spawn and initial persistence. `start_job` and `_running_job`
  refuse fail-closed when an unsupported-schema job file exists.
- **Read misses:** a missing, corrupt or non-object file, or a record with an
  unsupported/invalid `schema_version`, is treated as "no job"; missing fields
  receive the legacy defaults above and unknown legacy fields are dropped.
  Unlike a missing/corrupt file, an unsupported-schema file blocks start and
  write paths and stays byte-identical with its generation.
- **Effective lookup:** local and persisted records are compared by
  `generation` (higher wins), then same-job `ended`; ambiguous same-generation
  different-job records prefer the local entry. A persisted `running` record
  is reconciled on read (`_reconcile_orphan`) by one rule: only when no
  foreign process holds the runtime lock (fail-closed without `fcntl`), no
  matching local job exists in `JOBS` (same session and job id), and the
  agent leader/group is gone; the replacement dashboard's own lock does not
  protect non-local old records, and owner fields do not decide.
- **Pruning:** pruning an old chat session deletes its session file and its
  job file; the `vibe_storage` lock entries are not removed by `prune()`.
- **Public view:** `_public` exposes `id`, `state`, `status`, `session`,
  `message`, `code`, `params`, `timeout`, `timeout_source`, `started`,
  `progress` and the process-local `can_cancel`; `status` is always one of the
  six logical states of the model (empty/missing/unknown raw states normalize
  to `error`), `state` remains the compatibility projection preserving the raw
  persisted value, and other fields stay internal.

## Consequences for follow-up work

- R1–R6 must use one of the six logical states and one of the T1–T15 rows;
  adding a state or transition requires an ADR update first.
- Changes to the job file must keep schema version 2 compatible (missing
  fields use the legacy defaults) or introduce a new schema version and a
  documented migration; readers continue to accept legacy v1 files through
  the single migration function.
- Parallel dashboards, job continuation after timeout, mandatory sandboxing
  or idle timeouts are not supported and need their own ADR and ticket.
- The existing limitations remain: leader-based stop confirmation via `wait()`
  plus the empty POSIX process group is best effort and can stay blocking; on
  the sandbox path kernel PID-namespace termination cleans up descendants,
  while without the sandbox the process-group stop plus best-effort subreaper
  orphan collection apply (own-session descendants remain an explicit
  boundary; proving that no process survives is a non-goal; optional
  `systemd-run --scope`/cgroup stop not implemented); orphan reconciliation
  remains bounded by PID/PGID reuse; second-dashboard visibility remains a
  recorded known issue.
