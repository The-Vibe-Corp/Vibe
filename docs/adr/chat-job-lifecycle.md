# ADR: Chat job lifecycle — state model and operating assumptions

- **Status:** Accepted
- **Date:** 2027-01-01
- **Ticket:** GH-568 (R-0 — Architekturentscheidung: Zustandsmodell und Betriebsannahmen)
- **Scope:** Binds the support-chat job lifecycle implemented in
  `src/vibe/vibe_chat.py` by GH-472, GH-473, GH-474, GH-475, GH-476, GH-477
  and GH-566, and the follow-up work packages R1–R6. This ADR changes no
  code.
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

- The timeout path runs the same confirmed process-tree stop as cancel. Only
  after the tree is confirmed gone does the job become `error`/`job.timeout`;
  if confirmation fails, the job stays on the `stop_failed` path (see state
  model) and blocks a replacement start instead of claiming a terminal state.
- Late text, tool, progress and session events after the stop was requested
  are discarded and never reach the transcript, the job file or a terminal
  state.
- The UI never offers a resume action for an ended job; the user starts a new
  job.
- Auditing records exactly one terminal `job_end` with `state="error"`,
  `code="job.timeout"` once the stop is confirmed.

### D2 — Exactly one dashboard per runtime (lock); ownership is crash recovery only

**Decision (Entscheidung):** Exactly one dashboard process is supported and allowed per
runtime directory. This is enforced by the runtime binding lock
(`vibe_web.prepare_runtime()`, `web.lock`/`web.owner`, GH-479): a second
dashboard for the same runtime is refused before it can change the token,
instance or owner binding. The job ownership fields (`owner_pid`,
`owner_instance`) do **not** implement a multi-dashboard ownership model.
They identify the process image that started a job, support crash/orphan
reconciliation and limit cancellation to the owning process.

Consequences:

- A second dashboard for the same runtime is rejected with the existing
  "Dashboard läuft bereits" message; concurrent dashboards would need a
  separate runtime directory.
- A restarted or fresh process can read persisted terminal states and
  reconcile an orphaned `running` record (to `error`/`job.failed`) only when
  the old owner image is gone and the agent tree is confirmed gone; otherwise
  the record stays `running` and blocks replacement.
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
  changes this decision, the SPEC start-menu contract and the owner guard;
  it would also have to define cross-process cancel and live ownership.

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
process-tree stop is userspace `/proc`/pidfd confirmation and can remain
unconfirmed (`stop_failed`); a descendant that clears its inherited
environment and leaves the captured ancestry cannot be found by the token
scan.

Consequences:

- Vibe works on platforms without `bwrap` and does not block chat jobs on a
  missing sandbox in the default mode; the dashboard reports the missing
  write boundary separately.
- The audit log records `sandbox` `allow` only when the sandbox actually wraps
  the job, and `deny` for an explicitly enabled sandbox that fails closed.
- Security guarantees are conditional; callers must not treat the sandbox as
  mandatory containment. The fail-closed `on` mode is the opt-in for strict
  deployments.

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
- The watchdog checks `started + timeout` and starts the same stop path as
  cancel.

## State model

### Logical states

The lifecycle has six logical states:

| State | Meaning | Persisted projection in `chat/jobs/<sid>.json` | Terminal |
| --- | --- | --- | --- |
| `running` | Process started, no stop requested or a natural end is waiting for confirmed tree-gone. | `state="running"`, `stop_reason=""`, `code` not `job.stop_failed` | no |
| `stopping` | A stop (`cancel` or `timeout`) was recorded and its execution/confirmation is in progress in the owning process. | `state="running"`, `stop_reason="cancel"\|"timeout"`; `code` may still show `job.stop_failed` during a retry | no |
| `stop_failed` | A stop was requested but could not be confirmed or persisted; descendants may still be alive. Blocks replacement. | `state="running"`, `stop_reason="cancel"\|"timeout"`, `code="job.stop_failed"`, `params={"reason": …}` | no |
| `done` | Natural completion: exit code 0, no stream error, no stop pending, tree confirmed gone. | `state="done"`, `code=""` | yes |
| `error` | Start failure, non-zero exit (`job.exit`), stream failure (`job.failed`), confirmed timeout (`job.timeout`) or orphan reconciliation (`job.failed`). | `state="error"`, `code` set | yes |
| `cancelled` | Cancel requested and tree stop confirmed. | `state="cancelled"`, `code="job.cancelled"` | yes |

`stopping` and `stop_failed` are logical states of the running job. The job
file keeps `state="running"` for both because the persisted `state` field is
the compatibility projection used by readers and the UI; the stop state is
derived from `stop_reason` and `code`/`params`. Process-local flags
(`stop_active`, `stop_persist_failed`, `cancel_pending`, `cancelled`) are not
persisted and only coordinate the owning process. On the normal terminal
transitions (`_finish`, T6–T8/T10/T11) the writer clears `stop_reason` to `""`
and `agent_tree` to `null`; T2 writes `agent_tree: null`, while T3 and the
orphan reconciliation rows T9/T15 may persist the last parsed tree (T15 also
preserves a read `stop_reason`).

### Allowed transitions

Each row is the only allowed transition for its code path. A transition that
is not listed (for example `done → cancelled` or `stopping → done`) is
forbidden.

| ID | From | To | Trigger / precondition | Code path (`src/vibe/vibe_chat.py`) | Persisted result |
| --- | --- | --- | --- | --- | --- |
| T1 | new | `running` | `start_job` accepted (session exists, no running job for the session), process spawned; initial record persisted. If persistence fails and the tree is not confirmed gone, the job stays locally `running` and blocking without a file and without monitor/watchdog threads. | `start_job` job creation + `_persist_job`; `_stop_confirmed` branch for unconfirmed persistence failure | `state="running"`, `generation` assigned, `owner_pid`, `owner_instance`, `agent_pid`, `agent_pgid`, `agent_tree` written |
| T2 | new | `error` | `OSError`/`ValueError` from sandbox/argv or `_spawn` before a running state is published (includes explicit `on` sandbox without `bwrap`). Other spawn exceptions propagate unchanged and publish no job state. | `start_job` `except (OSError, ValueError)` branch (`job.failed`) | `state="error"`, `code="job.failed"`, `params={"detail": …}`, `ended` set |
| T3 | new | `error` | Initial `running` persistence fails and the spawned tree is confirmed gone. | `start_job` `if not persisted` + `_stop_confirmed` branch (`job.failed`) | `state="error"`, `code="job.failed"`, `params={"detail": "persist failed"}` |
| T4 | `running` | `stopping` | Stop requested by `cancel_job` or `_watchdog` timeout expiry; `_acquire_stop` records `stop_reason` and persists the refreshed tree. (`_monitor` and `_watch_failed_stop` only retry an already recorded stop, which is T13.) | `_acquire_stop` → `_persist_stop_locked` (success) | `state` stays `"running"`, `stop_reason` set, `agent_tree` refreshed |
| T5 | `running` | `stop_failed` | `_acquire_stop` cannot persist the stop state before any signal. | `_acquire_stop` (`not persisted`) → `_stop_failed_fields_locked` | `state="running"`, `code="job.stop_failed"`, `params={"reason": …}` (local only if persistence failed) |
| T6 | `running` | `done` | Leader exited with code 0, no stream error, no stop pending, tree confirmed gone. | `_monitor` → `_finish(job, "done", "")` | `state="done"`, `code=""`, `ended` set |
| T7 | `running` | `error` | Leader exited non-zero, no stream error, no stop pending, tree confirmed gone. | `_monitor` → `_finish(..., code="job.exit", params={"code": …})` | `state="error"`, `code="job.exit"`, `ended` set |
| T8 | `running` | `error` | Stream error and tree confirmed gone, no stop pending. | `_monitor` → `_finish(..., code="job.failed", params={"detail": …})` | `state="error"`, `code="job.failed"`, `ended` set |
| T9 | `running` | `error` | Orphan reconciliation on read: persisted `running` record of another/dead owner image, no `stop_reason`, agent/tree confirmed gone (reliable tree or legacy leader/group check). `_reconcile_orphan` computes a terminal record; write acceptance decides durability (see persistence-failure invariants). | `_reconcile_orphan` | If `_persist_record` accepts: `state="error"`, `code="job.failed"`, `params={"detail": "owner exited"}`, `ended` set written. If not accepted: the current readable record is returned unchanged (state depending on the file, typically the old blocking `running` record), or, if none is readable, the reconciled `error` record is returned for that read only (in-memory fallback, not persisted). |
| T10 | `stopping` | `cancelled` | Cancel stop confirmed: leader and captured tree gone (two clean passes), stop reason is `cancel`. | `_run_owned_stop` → `_finish_stop("cancel")` → `_finish(..., "cancelled", code="job.cancelled", allow_pending=True)` | `state="cancelled"`, `code="job.cancelled"`, `ended` set |
| T11 | `stopping` | `error` | Timeout stop confirmed: leader and captured tree gone, stop reason is `timeout`. | `_run_owned_stop` → `_finish_stop("timeout")` → `_finish(..., "error", code="job.timeout", allow_pending=True)` | `state="error"`, `code="job.timeout"`, `params={"seconds": …}`, `ended` set |
| T12 | `stopping` | `stop_failed` | Stop not confirmed (unreliable tracker, live/unproven tree, missing `/proc` or pidfd, churn) or stop persistence fails during execution (`_run_owned_stop`/`sync_tracker`/`_mark_stop_failed`). | `_run_owned_stop` failure → `_mark_stop_failed`; `_watch_failed_stop` starts only for a reliable tracker | `state="running"`, `code="job.stop_failed"`, `params={"reason": …}` (local only if persistence failed) |
| T13 | `stop_failed` | `stopping` | Retry/takeover: cancel takes over an inactive failed timeout stop (reason becomes `cancel`), cancel retries a failed cancel stop, or the watcher retries after a confirmed tree-gone; `_acquire_stop` persists the stop. | `cancel_job` / `_monitor` / `_watch_failed_stop` → `_acquire_stop` (success) | `state` stays `"running"`, `stop_reason` set, stop persistence refreshed |
| T14 | `stop_failed` | `stop_failed` | Retry/takeover cannot persist the stop state. | `_acquire_stop` (`not persisted`) → `_stop_failed_fields_locked` | stays `state="running"`, `code="job.stop_failed"` |
| T15 | `stopping` / `stop_failed` | `error` | Orphan reconciliation on read: persisted `running` record with `stop_reason` of another/dead owner image, a reliable tree with no live PID/token, no live agent leader/group. `_reconcile_orphan` computes a terminal record; write acceptance decides durability. An unreliable or explicit-null/invalid tree stays blocking. | `_reconcile_orphan` | If `_persist_record` accepts: `state="error"`, `code="job.failed"`, `params={"detail": "owner exited"}`, `ended` set written (the read `stop_reason` and `agent_tree` are preserved in that record). If not accepted: the current readable record is returned unchanged (state depending on the file, typically the old blocking `running` record), or, if none is readable, the reconciled `error` record is returned for that read only (in-memory fallback, not persisted). |

### Diagram

```mermaid
stateDiagram-v2
    [*] --> running : T1 start
    [*] --> error : T2 start failure / T3 persist failure + confirmed stop
    running --> stopping : T4 stop request persisted
    running --> stop_failed : T5 stop persistence failed
    running --> done : T6 exit 0, tree gone
    running --> error : T7 exit != 0 / T8 stream error / T9 orphan
    stopping --> cancelled : T10 cancel confirmed
    stopping --> error : T11 timeout confirmed
    stopping --> stop_failed : T12 stop unconfirmed
    stop_failed --> stopping : T13 retry/takeover
    stop_failed --> stop_failed : T14 retry persistence failed
    stopping --> error : T15 orphan with stop_reason
    stop_failed --> error : T15 orphan with stop_reason
    done --> [*]
    error --> [*]
    cancelled --> [*]
```

### Invariants and code mapping

- **Single terminal writer:** `_finish` is the only function that sets
  `done`, `cancelled` or terminal `error` for a running job. It refuses any
  transition unless the state is `running`, and refuses `done`/`job.exit`/
  stream `job.failed` while a stop is pending (`cancel_pending`,
  `stop_reason` or `cancelled`); only the stop path passes
  `allow_pending=True`.
- **All state mutation sites:** `job["state"]` is assigned only in
  `start_job` (creation as `running`, T1; direct `error` in T2/T3),
  `_finish` (T6–T8, T10, T11) and `_reconcile_orphan` (T9, T15). Logical
  `stopping`/`stop_failed` transitions change `stop_reason`, `code` and
  `params` in `_acquire_stop`, `_run_owned_stop`, `_mark_stop_failed` and
  `_stop_failed_fields_locked` (T4, T5, T12–T14). Every one of these
  assignments maps to exactly one table row above.
- **Terminal states are final:** a new job replaces the job file only with a
  higher `generation`; an existing job never leaves `done`, `error` or
  `cancelled`.
- **Pending stop blocks natural end:** once a stop is pending, the monitor
  cannot finish with `done`, `job.exit` or stream `job.failed`.
- **Unconfirmed stop blocks replacement:** `stop_failed` stays `running` in
  the job file and `_running_job` rejects a new start for the session until a
  confirmed transition (T10, T11, T15) or a new process image reconciles a
  verified tree-gone state.
- **Natural end waits for tree-gone:** if the leader exited but the captured
  tree is not proven gone (or the tracker is unreliable), the job stays
  `running` without a terminal state; there is no terminal row for it.
- **Cancel during an active stop** does not change the outcome of the
  running stop; cancel can only take over an inactive failed stop (T13).
- **Stop/start persistence failures:** a failed stop persistence before any
  signal or during stop execution results in `stop_failed` (T5, T12, T14);
  an initial-start persistence failure results in T3 when the stop is
  confirmed or in a locally blocking `running` job without a file when it is
  not (T1 note). On the stop paths (T4/T5/T12–T14) no signal is sent unless
  the refreshed stop state was persisted (`_acquire_stop`/`sync_tracker`/
  `_run_owned_stop` gate signalling on persistence); the T3 fail-closed
  cleanup and the rejected-start cleanup after a spawn race signal only that
  freshly spawned process without a persisted job state.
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

**Schema version:** Version 1 is the current format. It has no
`schema_version` field; a missing `schema_version` means version 1. Readers
ignore unknown extra fields and apply the legacy defaults below to missing
fields. A future incompatible change introduces `schema_version` with a new
integer value and must document the migration; current writers do not write
`schema_version`.

Required means the current writer (`_job_record`) always writes the field.
Legacy defaults are what readers (`_read_job`) substitute for older or
partial files.

| Field | Type | Required | Legacy default | Meaning / allowed values |
| --- | --- | --- | --- | --- |
| `id` | string | yes | `""` | Job ID (`cj_` + 12 hex characters); identifies the job within the session. |
| `chat` | string | yes | session ID from the filename | Chat session ID (`c` + 12 hex characters); must match the file name. |
| `state` | string | yes | `""` | Persisted state projection: `running`, `done`, `error` or `cancelled`. `stopping`/`stop_failed` are derived from `stop_reason`/`code`. Unknown values are preserved but treated as non-running. |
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
| `stop_reason` | string | yes | `""` | `""`, `cancel` or `timeout`; any other value reads as `""`. Set before any stop signal. `_finish` clears it to `""` on T6–T8/T10/T11; T15 orphan reconciliation preserves the read value, and T2/T3 start failures have `""`. |
| `agent_tree` | object or `null` | yes (written) | key absent (legacy) | `{"reliable": bool, "root_pid": int, "root_group": int, "token": str, "pids": [[pid, starttime|null], …]}`. Written at spawn and refreshed before every stop signal. `_finish` clears it to `null` on T6–T8/T10/T11; T2 writes `null` (no tracker), while T3 and T9/T15 may write the last parsed tree. **Key presence is significant:** an absent key marks a legacy record; a present `null` or invalid object is a declared-but-unusable tree and stays blocking in orphan reconciliation. Invalid entries force `reliable=false`. |

Process-local fields that are **never** written to the job file: `proc`,
`job_token`, `cancelled`, `cancel_pending`, `stop_active`, `stop_persist_failed`,
`stop_token`, `stop_tracker`, `runtime`, and the public view field `can_cancel`.
`_agent_tree_present` is a read-only marker added by `_read_job` to remember
whether the `agent_tree` key existed; it is never written back.

### Example (terminal timeout)

```json
{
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
 "stop_reason": "",
 "agent_tree": null
}
```

### Read/write rules

- **Ordered writes:** `JOBS_LOCK` → `STORE_LOCK` → the per-session write
  lock requested via `vibe_storage.locked(<sid>.write.lock)` (a logical path
  hashed into `vibe_storage`'s central lock directory, not a file inside
  `chat/jobs`). A candidate replaces the current file only if it has
  a higher `generation`, or the same generation, the same job ID and an
  `ended` timestamp not older than the current one. A delayed older writer
  cannot overwrite a newer record.
- **Serialized starts:** `vibe_storage.locked(<sid>.start.lock)` (same
  central lock directory) is held across the running-state check, generation
  assignment, spawn and initial persistence.
- **Read misses:** a missing, corrupt or non-object file is treated as "no
  job"; missing fields receive the legacy defaults above.
- **Effective lookup:** local and persisted records are compared by
  `generation` (higher wins), then same-job `ended`; ambiguous same-generation
  different-job records prefer the local entry. Persisted orphan records are
  reconciled on read (`_reconcile_orphan`).
- **Pruning:** pruning an old chat session deletes its session file and its
  job file; the `vibe_storage` lock entries are not removed by `prune()`.
- **Public view:** `_public` exposes `id`, `state`, `session`, `message`,
  `code`, `params`, `timeout`, `timeout_source`, `started`, `progress` and
  the process-local `can_cancel`; other fields stay internal.

## Consequences for follow-up work

- R1–R6 must use one of the six logical states and one of the T1–T15 rows;
  adding a state or transition requires an ADR update first.
- Changes to the job file must keep schema version 1 compatible (missing
  fields use the legacy defaults) or introduce a new schema version and a
  documented migration.
- Parallel dashboards, job continuation after timeout, mandatory sandboxing
  or idle timeouts are not supported and need their own ADR and ticket.
- The existing limitations remain: `/proc`-based stop confirmation is best
  effort and can stay blocking; a descendant that clears its token and leaves
  the captured ancestry is outside discoverability; second-dashboard
  visibility remains a recorded known issue.
