# Support chat

Status: current as of 2026-12-10 (vibe 0.21.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

The dashboard embeds a floating support chat that talks to the universal Vibe agent.
It is a global overlay, not a view: it lives next to `#nv-main` and keeps its
conversation, size and scroll position when the user switches views.

## Availability

- The chat exists only while a global agent holds the reserved `vibe` role
  (`vibe_agents.vibe_agent_name()`). Without that agent the widget is hidden and
  the API reports `available: false`; no session is created.
- The launcher follows changes to that role without a full page reload:
  assigning or creating the central agent through the UI refreshes `/api/chat`
  immediately, and the shell's five-second status poll reconciles changes made
  in another tab. A refresh that finds the chat already available keeps its open
  session and messages untouched.
- The agent's configured model is used for the chat. A missing model is reported
  by the agent status but does not invent a model ID.

## Layout and interaction

- A launcher button sits at the bottom right. Opening it from the closed state
  starts a new session; minimizing keeps the session and reduces the widget to a
  compact pill, so as little UI as possible is covered.
- While a right-side context panel such as the ticket detail is open, the chat
  does not cover its controls (`GH-541`). Where there is room (600 px and wider
  for the closed or minimized launcher, 880 px and wider for the open
  window-sized chat), the widget shifts left beside the panel. On narrower
  viewports the open chat sits behind the context panel while the panel is open
  and returns to the foreground when it closes; below 600 px the panel reserves
  bottom padding so its controls clear the unshifted launcher. The left-side
  position, an open full-screen chat and the edit-view overlay behavior remain
  unchanged.
- A position toggle in the header moves the widget between the bottom right and
  the bottom left. A size toggle switches the panel between its windows size and
  a full-screen view (analogous to the output focus mode); Escape leaves the
  full-screen view without closing the conversation. Both layout preferences are
  stored in `localStorage` and survive a reload, while the open/minimized state
  stays in `sessionStorage`.
- The panel has a header (title, new session, minimize, close), a session
  selector, the message log, open questions, an optional apply area, the
  composer (with a cancel button while the job is cancellable), and a status
  line.
- The status line is bound to the logical `status` of the public job view
  (`running`, `stopping`, `stop_failed`, `done`, `error`, `cancelled`) and
  sets `data-state` to that status. Each state has exactly one localized text:
  - `running`: the localized progress base
    (`Der Assistent antwortet …` / `The assistant is replying …`), the last
    tool name when reported (` · letztes Werkzeug: <tool>` / ` · last tool:
    <tool>`) and the elapsed time since job start (` · seit <N> s` / ` · <N> s
    elapsed`). A recovered running job of another or older process has
    `can_cancel: false` and appends the localized hint `Abbruch nur im
    startenden Dashboard möglich` / `cancellation only possible in the
    starting dashboard`. The elapsed seconds are refreshed by the one-second
    timer while the chat stays open, not only when an API response arrives.
    Only the normalized tool name is shown; tool arguments, descriptions,
    paths and results never appear.
  - `stopping`: `Der Auftrag wird beendet …` / `Stopping the job …`.
  - `stop_failed`:
    `Der Agentenprozess konnte nicht bestätigt beendet werden.` / `The agent
    process could not be confirmed as stopped.`
  - `done`: `Abgeschlossen.` / `Completed.`, shown even when the session
    already contains messages.
  - `error`: the code-based localized error text (`Zeitüberschreitung: …` /
    `Timeout: …`, exit code, failure detail, or fallback `Fehler` / `Error`).
    An empty, missing or unknown persisted job `state` is normalized to
    public `status="error"` (the compatibility `state` keeps the raw value);
    the older frontend fallback without a valid `status` derives the same
    `error` state, shows the fallback error text, hides cancel and enables
    sending instead of showing the empty-message placeholder.
  - `cancelled`: `Abgebrochen.` / `Cancelled.`
- Busy statuses (`running`, `stopping`, `stop_failed`) disable the send
  button; `done`, `error` and `cancelled` enable it.
- The cancel button is visible only in `running` and `stop_failed` when
  `job.can_cancel` is not `false`; it carries `Abbrechen` / `Cancel` in
  `running` and `Erneut abbrechen` / `Cancel again` in `stop_failed` as text,
  `aria-label` and `title`. It triggers the same cancel action as the API
  (`action: cancel` for the active session). In `stopping` it is hidden, and a
  recovered `stop_failed` job with `can_cancel: false` also hides it. After the
  confirmed stop the status shows `Abgebrochen.` / `Cancelled.`, the button
  disappears and sending is enabled again (`GH-473`); a click on `Erneut
  abbrechen` retries the failed stop and updates the status from the response.
  If the cancel action is rejected by the API (`data.ok === false`, for example
  `chat.job_not_cancellable`), the localized error is shown with
  `data-state=error` and kept across the one-second poll until a new send, a
  session switch or a successful cancel clears it.
- Polling contract (`GH-574`): while the chat is open with a session, the
  one-second timer always refreshes elapsed time and open questions, but
  `GET /api/chat?session=<id>` runs only while the logical status is `running`
  or `stopping`. When a poll or send response changes the job from an active
  status (`running`/`stopping`) to a non-active status (`done`, `error`,
  `cancelled`, `stop_failed`), exactly one completion refresh GET follows;
  after that no automatic session GETs occur for that job until a mutation
  (send, cancel, select, new session). Opening or selecting a session whose job
  is already terminal or `stop_failed` performs only the initial load and no
  periodic session polls; restoring a saved-open chat uses the already applied
  boot response and issues no second session GET. There is no automatic
  refresh on window focus or
  visible `visibilitychange`, no late-reply hint and no separate background
  status; late persisted replies after a terminal job are not loaded
  automatically (`GH-475` scenarios removed per ADR D1/D2).
- Unchanged session polls only update session data, job and status; they do not
  replace the message DOM or reset `scrollTop`, so scroll position, selection
  and focus in the transcript survive unchanged polls. Changed sessions still
  render and scroll to the bottom as needed.
- Responses for a switched session are ignored. Starting a send, a session
  selection, a new session or a cancel invalidates older in-flight session
  polls (and the send result invalidates polls started during its POST), so a
  pre-mutation snapshot cannot overwrite the newer running/composer state.
- The widget is styled with the Nova design tokens and follows light, dark and
  accent themes. The chat is fully localized (German source keys, English
  translations).

## Sessions

- Each conversation is one JSON file under `<runtime>/chat/<id>.json`.
- The last job metadata for a session is stored separately under
  `<runtime>/chat/jobs/<id>.json`. The session file format is unchanged, so
  existing sessions without a job file remain readable and simply report no
  job.
- The last five sessions are kept; older ones are deleted automatically when a
  session is listed or created, together with their matching job file.
- Opening the chat from the closed state starts a new session. The user can
  start another one with the new-session button or resume one of the stored
  sessions from the selector.
- A session remembers the opencode session ID, so continuing a stored session
  continues the agent conversation instead of starting from scratch.
- The active session ID is kept per tab in `sessionStorage` alongside the
  open/minimized state. A page reload restores that session via
  `GET /api/chat?session=<id>`, so the conversation and a running job remain
  visible; a reloaded open chat resumes polling until the answer arrives
  (`GH-462`). An unknown or removed session ID is dropped cleanly, and losing
  chat availability clears it.

## Agent jobs

The binding state model, operating decisions (single dashboard per runtime,
total timeout without reattach, optional best-effort sandbox) and the
versioned job-file schema are documented in the ADR
[Chat job lifecycle](../../adr/chat-job-lifecycle.md) (`GH-568`).

- Sending a message stores the user message in the session immediately before
  the job starts, so it is visible during the run and survives a reload; the
  assistant reply is appended to the same session when the job completes
  (`GH-462`).
- Sending a message starts `opencode run --standalone --auto --thinking
  --format json --agent <vibe agent> [--model ...] [--session ...] <prompt>` in
  the runtime directory as a background job.
- The prompt handed to the harness is a short German capability hint followed
  by two newlines and the unchanged user text. The hint tells the agent that it
  can ask interactive questions with `vibe ask "Frage" --option "A" --option
  "B" --runtime <runtime>` (rendered in the chat as a question card with option
  buttons) and continue waiting with `vibe ask --wait <id> --runtime
  <runtime>`; without an answer in time, the command exits with code 3 and the
  question stays open. In autonomous mode questions are not possible, so the
  agent decides itself.
- The same hint lists the internal dashboard routes as Markdown links of the
  form `[Label](#/route)`, which the chat renders as navigation buttons, so the
  agent can point users to Start, a project and its tabs, agents and agent
  detail, teams, models, activity, evaluations and settings.
- The hint is passed to the process on every job, including follow-up jobs with
  a stored opencode session. It is never written to the chat session file; only
  the caller stores messages, unchanged.
- Only one job runs per chat session. Every job has a total timeout measured
  from its start (not an idle timeout) and is stopped via its job leader
  (`bwrap` when the sandbox is active); a cancel action is available through
  the API and through the UI cancel button.
  The timeout defaults to `JOB_TIMEOUT = 300` seconds. It can be configured
  with the environment variable `VIBE_CHAT_TIMEOUT`; valid values are positive,
  finite numbers (float parsing, surrounding whitespace tolerated), and
  precedence is explicit `start_job(..., timeout=...)` over a valid
  `VIBE_CHAT_TIMEOUT` over the default. An explicit argument keeps the minimum
  normalization `max(0.05, float(...))`. Invalid values (empty, non-numeric,
  zero, negative, NaN or infinity) are ignored and fall back to the safe
  default, so the environment can never disable the protective limit. When the
  limit expires, the leader is stopped with confirmed SIGTERM/SIGKILL
  escalation and only then does the job end as `error`/`job.timeout` with
  `params={"seconds": ...}`; continuing a job after a timeout is deliberately
  not implemented (see Agent jobs for the stop model). `vibe ui start` (including the
  start without an explicit `start` subcommand) explicitly exports the
  caller's `VIBE_CHAT_TIMEOUT` into the dashboard tmux session after sourcing
  `~/.bashrc`, using `shlex.quote` so whitespace and shell special characters
  arrive literally without shell evaluation. This also overrides a stale value
  held by an already running tmux server; when the caller leaves the variable
  unset or empty, the session gets an empty value (removing the stale server
  value), so the safe default 300 seconds applies.
- Progress for a running job is the last tool name and its timestamp
  (`progress: {"tool": <name>, "at": <epoch seconds>}` or `null` before the
  first tool event), persisted to the job file when a tool event arrives. The
  tool name comes from `part.tool` or `part.name` (fallback `?`), has its
  whitespace normalized and is truncated to at most 80 characters. Tool
  arguments, descriptions, paths, results and status details are never copied
  into `progress`; the separate audit log still records redacted tool events.
- Job metadata (schema version 2: `schema_version`, `id`, `chat`, `state`,
  `session`, `message`, `code`, `params`, `timeout`, `timeout_source`,
  `started`, `ended`, `generation`, `owner_pid`, `owner_instance`,
  `agent_pid`, `agent_pgid`, `progress`, `stop_reason`, without process or
  runtime objects) is written
  through the shared storage layer
  (`vibe_storage.write_text(..., mode=0o600)`) to
  `<runtime>/chat/jobs/<id>.json`. `timeout_source` is `default`, `env` or
  `argument`. The public job view returned by `_public`, `job_view`,
  `GET /api/chat` and `POST /api/chat` exposes the derived logical `status`
  (always one of `running`, `stopping`, `stop_failed`, `done`, `error` or
  `cancelled`; empty, missing or unknown persisted `state` values normalize to
  `error` while `state` stays the compatible persisted projection preserving
  the raw value and remains `running` for `stopping`/`stop_failed`),
  `timeout`, `timeout_source`, `started`, `progress`
  and the boolean `can_cancel` in addition to the existing fields. `can_cancel`
  is `true` only for a `running` job with a local
  `JOBS` entry of the current process; persisted/recovered running jobs without
  a local entry and all non-running states report `false`. All historical or
  partial job files (missing `schema_version` means legacy version 1, explicit
  version 1, or partial records) pass through the single migration function
  `_migrate_job_record(record, sid)`, which always yields exactly the schema-v2
  fields with safe defaults (`timeout_source="default"`, `progress=None`,
  numeric `timeout`/`started`/`ended`, zero owner/agent PIDs, empty
  `owner_instance`/`stop_reason`, `chat` from the session ID when missing),
  drops unknown legacy fields such as `agent_tree`, and treats unsupported or
  invalid `schema_version` values as unreadable (`None`). Numeric defaults are
  safe for NaN, infinity and huge JSON integers (`OverflowError` -> `0`, with a
  valid `progress.tool` kept at `at=0`). An existing file with an unsupported
  or invalid schema is preserved byte-for-byte: `_read_job`/`job_view` return
  `None`, `start_job` refuses with `ValueError` without spawning, and
  `_persist_record`/`_persist_job` return `False` without overwriting or
  resetting its generation. Writers normalize before ordering and always emit
  `schema_version=2` with only those fields.
  Writing requests atomic replacement via a temporary file in the directory
  and owner-only mode; actual atomicity,
  `flock` mutual exclusion and permission enforcement depend on filesystem
  support and are best effort on FUSE/NTFS, as documented for `vibe_storage`
  (V-005 in [baseline](../../baseline.md), security and data integrity in
  [SPEC.md](../../../SPEC.md)). It is persisted when the job starts in state
  `running`, whenever the captured opencode session changes while the job is
  still `running`, when progress is updated for a tool event while `running`,
  and on every terminal path (`done`, `error` for
  exit/timeout/spawn failures, and `cancelled`). `owner_instance` is a fresh
  random identifier per process image (`OWNER_INSTANCE`), so an `execv` restart
  with the same PID still produces a different owner instance; `agent_pid` is
  the spawned child PID (or 0 when unavailable) and `agent_pgid` its process
  group (on POSIX from `os.getpgid`, fallback PID; elsewhere equal to the PID).
  A late session capture against an already terminal job is ignored (no session
  change, no write).
- The module-head comment in `src/vibe/vibe_chat.py` documents the binding lock
  order: the per-session start lock (`start_job`) before `JOBS_LOCK` before
  `STORE_LOCK` before the per-session job-write and session file locks
  (`vibe_storage.locked`). The spawn worker lock is only taken under the start
  lock and never together with `JOBS_LOCK`/`STORE_LOCK`; no path takes an
  earlier lock while holding a later one. Writes are serialized with the
  session writes under the store lock and then an additional per-session
  job-write lock. Each write re-reads the current persisted record and rejects
  a candidate that is not newer: a lower
  generation never overwrites a higher one, and within the same generation only
  the same job ID may advance by a later `ended` timestamp. A delayed old
  writer therefore cannot overwrite a newer persisted job.
- Each job gets a monotonic integer `generation` assigned under the per-session
  start lock as `max(local, persisted) + 1`; legacy records without a
  generation count as 0. `GET /api/chat?session=<id>` and `POST /api/chat` with
  `action: select` resolve the job from the local process map and persisted file
  by that generation: the explicitly higher generation wins regardless of wall
  clock time or `ended=0`. For the same generation and same job ID, the later
  `ended` timestamp wins; for different job IDs with the same generation,
  `ended` does not decide and the local entry is preferred on ambiguity. A newer
  persisted record therefore wins over a stale local entry, so a stale process
  cannot hide a newer job. Missing or corrupt job files are treated as no job;
  partial files fall back to empty defaults for missing fields. Persistence is
  shared through the runtime directory and survives a dashboard restart or a
  fresh process reading the same runtime. The current binding contract allows
  only one dashboard owner per runtime and refuses a second dashboard
  deterministically via the process-lifetime runtime lock (`runtime.lock`,
  `flock`; `SPEC.md` start menu, `GH-479`, `GH-568` D2, `GH-571`); where
  `fcntl` is unavailable the previous live-owner check
  (`vibe_services.active_web_owner(..., ignore_pid=os.getpid())`) refuses a
  second dashboard before modifying the binding, and orphan recovery fails
  closed. Cross-process reading works at storage level, but a concurrent second
  dashboard is not supported, and the single-dashboard path was chosen without
  a multi-dashboard lease (parallel dashboards require a separate decision and
  ticket).
- Concurrent job starts for one session (threads or processes sharing a runtime)
  are serialized through `vibe_storage.locked` on the dedicated lock path
  `<runtime>/chat/jobs/<id>.start.lock`, held across the running-state check,
  generation assignment, process spawn and initial state persistence. Inside
  the lock the start re-checks both the local entry and the effective persisted
  state and rejects a running job without spawning another process, using the
  same error as the local single-job guard. A terminal persisted job remains
  replaceable by a new job. If persisting the initial `running` record fails
  after the spawn, the start fails closed, stops the leader via
  `_stop_confirmed` and starts no lifecycle thread. The process is
  spawned from a persistent daemon spawn thread (`GH-566`) with
  `start_new_session=True`, so the `bwrap` leader is the process/session group
  leader; `--die-with-parent` (`PR_SET_PDEATHSIG`) only fires when the
  dashboard process itself exits, not when the request that started the job
  returns, and spawn exceptions still propagate unchanged to `start_job`. Stop
  signals the leader handle and the job process group: `_signal_leader` sends
  SIGTERM (then SIGKILL after the bounded grace) to the leader through its
  process handle (`terminate()`/`kill()`, with a POSIX `os.kill` fallback only
  when no handle method exists), `_signal_group` sends the same signals to the
  job's POSIX process group (never to the caller's own group), and
  `_wait_leader` confirms the leader's exit with `wait(timeout=...)`, reaping
  the child. `_stop_confirmed` escalates once after the grace period and, when
  the job has its own process group, only confirms the stop after the group is
  empty (`killpg(pgid, 0)` returns `ESRCH`), reaping adopted zombies first.
  On the sandbox path, `bwrap --unshare-pid --die-with-parent --new-session`
  keeps the job in a PID namespace; when the leader (PID 1 of the namespace)
  dies, the kernel ends the remaining processes in that namespace, so no
  userspace process-tree enumeration, pidfd signalling, `/proc/<pid>/environ`
  token scan or job token is used. Popen inherits the normal environment and no
  job token is passed to the sandbox. Without the sandbox there is no PID
  namespace; the job runs in its own process group and the dashboard process
  is a best-effort Linux child subreaper (`GH-570`), with the limits described
  under [Garantien und Grenzen](#garantien-und-grenzen). Each job has one
  lifecycle thread (`_lifecycle`) that reads stream events without blocking in
  bounded batches (at most 100 queued items or 4 chunks / 256 KiB per call, with
  a 4 MiB practical single-line size limit measured in UTF-8 bytes excluding
  at most one trailing LF and then at most one trailing CR — so LF/CRLF
  terminators do not count and extra CRs do — that reports a stream error
  without discarding earlier valid lines), polls process end, waits on the timeout
  deadline and the cancel/stop event with `threading.Event.wait(timeout)`, and
  executes the acquired stop; the former monitor, watchdog and failed-stop
  watcher threads are gone. The non-descriptor pump uses a bounded queue
  (`STREAM_QUEUE_MAX = 100`) with timed bounded puts and a stop event; a
  consumer-side oversized line sets stream error/EOF and closes/stops the pump,
  and `_lifecycle_loop` closes the stream in a `finally` on every terminal or
  error/exit path so continuous production cannot grow memory. Each successful
  stop acquisition installs a fresh `stop_done` event so an old failed attempt
  cannot notify a newer cancel retry; the `lifecycle` handle is process-local,
  managed under `JOBS_LOCK` and never persisted. If lifecycle thread
  creation/starting fails or the lifecycle thread raises an unexpected
  exception, the job fails closed: the leader is stopped synchronously. For
  entry state `running`/`stop_failed` this ends as terminal `error`/`job.failed`
  with a lifecycle detail when confirmed, or blocking `stop_failed` with
  `lifecycle=None` when unconfirmed (a later cancel then executes the stop
  synchronously). Entry state `stopping` follows its recorded reason instead:
  confirmed cancel -> `cancelled`/`job.cancelled`, confirmed timeout ->
  `error`/`job.timeout`, unconfirmed -> `stop_failed` preserving `stop_reason`.
  Retiring a dead lifecycle attempt is attempt-aware: an old attempt only
  signals its own completion event and compare-and-set state protects a newer
  cancel takeover's `stop_reason`/state, while an active takeover is completed
  so `cancel_job` returns a concrete outcome. Natural
  completion observes stream end and a confirmed process exit and finalizes
  `done`, `job.exit` or `job.failed` only then; there is no tree-gone wait
  loop. Stream errors also wait for the leader exit and then finalize
  `job.failed`. If the leader exit cannot be confirmed, the job stays
  non-terminal and blocking rather than claiming a terminal stop. Before every
  stop signal the stop state (`stop_reason`) must be persisted; a failed write
  aborts the stop before any signal, restores the previous `stop_reason` and
  leaves the job visibly blocking (`job.stop_failed`) with the attempted reason
  in `code`/`params`. A fresh pre-signal failure restores `stop_reason=""`
  and never auto-finalizes; a failed cancel retry of an earlier signaled
  timeout restores `stop_reason="timeout"`, and the earlier signaled timeout
  attempt can still finalize as `error`/`job.timeout` after a confirmed leader
  exit (the code stays `job.stop_failed` until then). The owning job carries the single logical status variable
  `state` (`running`, `stopping`, `stop_failed`, `done`, `error`, `cancelled`)
  plus `stop_reason`; the persisted job file and public view project
  `stopping`/`stop_failed` to `state="running"` with `code`/`params` as before.
  A successful stop acquisition (including a retry/takeover of a failed stop)
  clears stale stop-failure `code`/`message`/`params`, so the persisted
  `stopping` record (`state="running"`, `stop_reason="cancel"|"timeout"`,
  empty code) derives unambiguously as `stopping`; a failed acquisition keeps
  or restores the blocking `job.stop_failed` fields.
  Only after a confirmed leader stop does the local job become terminal with
  message and parameters (and a best-effort terminal write avoids a lingering
  running file), so the next start can retry. If termination cannot be
  confirmed, the local job stays blocking active (`stop_failed`, projected as
  `running`, without a retryable `job.failed`) and a subsequent start is
  rejected; no watcher thread is spawned and signals are not retried
  automatically. On filesystems without working `flock`, this serialization is
  best effort like the rest of `vibe_storage`.
- Orphan recovery has exactly one decision path for a persisted `running`
  record. Reading the job via the effective lookup or starting a job leaves the
  record unchanged while a **foreign** process holds the runtime lock
  (`<runtime>/runtime.lock`, an exclusive non-blocking `flock`;
  `held_lock_foreign`), while the current process tracks a matching local job
  in `JOBS` (same session and job id; a just-finished local result is protected
  too so a stale `running` read cannot overwrite it), or while the agent is
  alive (`agent_pid` is 0 or both its leader and its POSIX process group
  `agent_pgid` are gone counts as dead). The replacement dashboard's own newly
  acquired runtime lock does **not** protect a non-local old record: after a
  crash or restart, the new dashboard reconciles dead old jobs and later
  reconciles a surviving agent once it dies. `owner_pid` and `owner_instance`
  do not decide. Without `fcntl`, lock ownership cannot be determined, so
  orphan reconciliation fails closed (`held_lock_foreign` is `True`, no
  automatic reconciliation). Otherwise the record becomes terminal `error`
  with code `job.failed`, a nonempty fallback message, parameters
  (`owner exited`) and an end timestamp, persisted at the same generation; a
  read `stop_reason` (T15) is preserved. Agent liveness is zombie-aware: an
  exited but unreaped leader does not count as alive; on POSIX it is reaped
  with `waitpid(..., WNOHANG)` when it is our child, and an unreaped zombie is
  detected via `/proc/<pid>/stat` state `Z` even when it is not our child.
  Even after the leader is reaped or dead, a surviving group
  (`os.killpg(agent_pgid, 0)`) keeps the agent alive, such as a grandchild
  ignoring SIGTERM in the session's process group. `job_view` never terminates
  a surviving child, and terminal states (`done`, `error`, `cancelled`) remain
  unchanged. A stale `running` record blocks replacement starts without a spawn
  while a foreign lock is held, a matching local job exists, or the agent is
  alive. New job records carry `schema_version=2`, `stop_reason`, and no
  `agent_tree`; `owner_pid`/`owner_instance` remain metadata only. The liveness
  check is bounded by PID/PGID reuse, as noted above.
- Cancellation and timeout use the same leader stop. Both atomically record a
  stop reason (`cancel` or `timeout`) under `JOBS_LOCK` before any signal, so
  the lifecycle thread cannot finish the job early as `done` or `job.exit`.
  A successful stop acquisition clears stale stop-failure
  `code`/`message`/`params` so the persisted `stopping` record derives as
  `stopping`. A failed stop-persistence restores the previous `stop_reason`
  while `code`/`message`/`params` keep or restore `job.stop_failed` with the
  attempted/preserved reason: a fresh
  failure leaves `""` and never auto-finalizes, while a failed cancel retry of
  an earlier signaled timeout restores `timeout`, allowing that earlier
  signaled attempt to finalize as `error`/`job.timeout` after confirmed leader
  exit (code unchanged `job.stop_failed` until then); only a persisted,
  signaled failed stop keeps a non-empty `stop_reason`. Text,
  session, progress and audit events after the stop was requested are
  discarded at the single central gate `_event_gate` under `JOBS_LOCK` and are
  neither persisted nor appended to the transcript. Only after `_stop_confirmed`
  confirms the leader exited (via `wait()`, reaping it) does the job become
  `cancelled`/`job.cancelled` (cancel) or `error`/`job.timeout` (timeout). If
  termination cannot be confirmed, the job stays blocking active (`stop_failed`
  projected as `running`) and exposes the failed stop as `code="job.stop_failed"`,
  a non-empty message and `params={"reason": "cancel"|"timeout"}` in the public
  view and persisted record; no terminal `job.cancelled` or `job.timeout` is
  persisted, and replacement starts are rejected without spawning. A cancel
  request for a locally running job remains retryable and can take over an
  inactive failed timeout stop; each successful stop acquisition clears stale
  stop-failure `code`/`message`/`params` and creates its own `stop_done` event,
  so an old failed attempt cannot release a newer cancel retry and the retry is
  persisted unambiguously as `stopping`. The same single lifecycle thread finalizes a later confirmed
  leader exit according to the stored non-empty stop reason without another
  signal; a stop_failed with empty `stop_reason` (persistence failed before any
  signal) stays blocking instead of auto-finalizing. A cancel during an active
  stop does not change that stop or its outcome. When no usable lifecycle
  thread exists (`lifecycle=None`, e.g. an unpersisted locally blocking running
  job or a fail-closed lifecycle failure), `cancel_job` executes the stop
  synchronously instead of waiting for a thread completion. The
  session-capture event is serialized under `JOBS_LOCK` with the central gate
  and stop check, so a late `session` event cannot overwrite the stored
  opencode session after cancel/timeout returned.
  Live process ownership remains with the starting process: a restarted or other
  process can read the persisted running or terminal state, but it cannot
  cancel a job owned by another process or a live job. `POST /api/chat` with
  `action: cancel` rejects such a recovered running job with `ok: false`, the
  stable code `chat.job_not_cancellable` and the German fallback message
  `Dieser laufende Auftrag kann nicht von diesem Dashboard abgebrochen werden.`
  (without any job it stays `chat.no_job`); local running jobs are cancelled as
  before, and no cross-process kill is attempted (scope exception; the GH-472
  ownership limit remains). A persisted stale `running`
  record blocks a replacement start without a spawn while a foreign runtime
  lock is held, a matching local job exists, or the agent leader/group is
  alive; otherwise it is reconciled as described above (including by a
  restarted dashboard holding its own new lock). PID/PGID reuse is a remaining
  limit of the agent liveness check: a reused PID or process group can make a
  dead agent look alive and delay reconciliation. `owner_pid` and
  `owner_instance` are recorded as metadata only, not as a conflict decision.
- The JSON event stream is parsed line by line. Only `text` and `error` parts
  are stored as assistant messages. Reasoning/thinking parts are discarded and
  never reach the transcript or the UI.
- The agent process inherits the runtime environment, so it can use the same
  Vibe configuration and ask questions through the existing question store.
- Since GH-307 the job is wrapped in the assistant sandbox when it is enabled
  (`VIBE_ASSISTANT_SANDBOX`, default `auto`): the opencode process sees only the
  Vibe installation, `~/.config/opencode`, the registered project roots, the
  Vibe runtime and its work directory instead of the whole `$HOME`. Without
  bubblewrap, `auto` keeps the previous behavior and `on` fails closed as a job
  start error.
- Since GH-471 the sandboxed job receives the standard proxy variables
  (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY` and their lowercase
  variants, only when set and non-empty) so opencode can reach the configured
  model provider through the host proxy. Provider credentials, the opencode
  password and other host secrets remain excluded, and proxy credentials are
  redacted from the audit log.
- Every tool event, error and job lifecycle transition of the job is recorded
  in `<runtime>/assistant-audit.jsonl` (`GH-476`); a failing audit write or
  import never stops or changes the job. Tool events carry the session ID,
  redacted arguments and result size and also update the public job progress
  with only the normalized tool name and timestamp, never the arguments or
  result. Error events from the agent stream carry `args.job_id` and
  `args.chat_session` in addition to their redacted short reason.
- Chat jobs use the audit tool `chat` for lifecycle entries:
  `job_start` is written after the job ID and start parameters exist and
  records `args.job_id`, `args.chat_session`, `args.timeout` and
  `args.timeout_source`; prompts, complete argv and secrets are never
  recorded. `sandbox` records `decision="allow"` with `args.job_id` and
  `args.chat_session` only when the assistant sandbox actually wraps the
  opencode call; an explicitly enabled sandbox that cannot be built fails
  closed and records `decision="deny"` with a short reason, while `off` and
  `auto` without `bwrap` record no `allow`. Exactly one terminal `job_end` is
  written per transition to `done`, `error` or `cancelled` with
  `args.job_id`, `args.chat_session`, `args.state`, `args.code`, a
  non-negative numeric `args.duration_s` and a short `reason` (never empty for
  error, timeout or cancel). This covers normal completion, non-zero exit
  (`job.exit`), stream, spawn and sandbox failures (`job.failed`), timeout
  (`job.timeout`) and cancellation (`job.cancelled`). Audit arguments and
  reasons pass through `vibe_audit.redact`, so secret-looking fields, URL
  credentials and overly long text stay redacted. A failed chat run is
  therefore traceable through `vibe assistant audit` by job ID, end state,
  code and duration without logging prompts or credentials.

## Garantien und Grenzen

This section describes what the unsandboxed fallback path guarantees and what
it does not guarantee (`GH-570`, decision R-2, variant B).

Guaranteed without `bwrap`:

- Each chat job runs in its own POSIX process group and session
  (`start_new_session=True`), separate from the dashboard's process group.
- Cancel and timeout send `SIGTERM` to the job leader handle and to the job's
  process group; after the grace period they escalate to `SIGKILL` for both.
  The caller's own process group is never signalled.
- Before the job becomes `cancelled`/`job.cancelled` or
  `error`/`job.timeout`, the leader's exit is confirmed via `wait()` and the
  job process group is confirmed empty (`os.killpg(pgid, 0)` fails with
  `ESRCH`), including reaping adopted zombie children. If that confirmation
  fails, the job stays blocking `running` with `job.stop_failed` instead of
  claiming a terminal state.

Best effort and explicit limits:

- The dashboard process enables the Linux child subreaper at startup
  (`PR_SET_CHILD_SUBREAPER` via `prctl(36, 1, 0, 0, 0)`, wrapped best effort;
  unsupported platforms or kernels never prevent startup). Orphaned direct
  children adopted from a stopping job are collected after the leader ends,
  terminated with `SIGTERM`/`SIGKILL` and reaped, protecting pre-existing
  dashboard children (baseline) and leaders/groups of other active chat jobs.
  Failures in this collection never turn a stop with a confirmed empty job
  group into `stop_failed`.
- Descendants that create their own session or process group with `setsid` or
  detach from the job's session are an explicit boundary: they are not covered
  by the process-group stop and are not guaranteed to be collected. There is
  no proof that no descendant process survives; proving that is a non-goal.
- An optional `systemd-run --scope` start with cgroup-based stop (`cgroup.kill`)
  was considered and deliberately not implemented (simplest solution, no new
  dependency). It remains an optional future possibility, not current
  behavior.
- On the sandbox path the `bwrap` PID namespace remains the kernel-level
  cleanup mechanism; this fallback only applies when the sandbox is not active.

## Questions and answers

- Open agent questions from `$VIBE_RUNTIME/questions` appear inside the chat.
- Each question renders its suggested options as buttons plus a free-text field
  when the question allows free text. Answers use the existing
  `POST /api/questions` endpoint (zero-based option index or text).
- Answered questions disappear from the chat and from the shared question
  banner/mailbox.
- Questions created by a waiting run or preflight agent carry `origin="run"`
  (`assist_preflight` and `assist_barrier`); legacy and other questions have an
  empty origin and stay unchanged. A run-origin card is marked before the user
  answers: it carries `data-nv-question-origin="run"`, the visible badge
  `Agent im Lauf` / `Agent in the run`, the note
  `Deine Antwort geht an den wartenden Lauf-Agenten, nicht an den Chat.
  Fortschritt und Ergebnis erscheinen im Laufprotokoll.` / `Your answer goes
  to the waiting run agent, not to the chat. Progress and result appear in the
  run log.`, and, for a named project, a link `Laufprotokoll öffnen` /
  `Open run log` to `#/project/<name>/output`. Non-run cards show none of
  these markers.
- Answering a run-origin question still posts only to `POST /api/questions`;
  the chat never sends the answer to `/api/chat` and never fabricates an
  assistant reply. After a successful answer the card is removed and a
  persistent status notice (`div[data-nv-chat-question-status]` with
  `data-question-id` inside `[data-nv-chat-questions]`, not in the message
  log) shows `Antwort an den Agenten im Lauf gesendet. Fortschritt und
  Ergebnis im Laufprotokoll.` / `Answer sent to the agent in the run. Progress
  and result in the run log.` together with the same run-log link. The notice
  remains visible across subsequent `/api/questions` polls, which reconcile
  only question cards (`[data-nv-chat-question]`).

## Rendering

- Assistant messages are rendered as Markdown: headings, paragraphs, lists,
  blockquotes, inline code, bold/italic and links.
- Fenced code blocks are highlighted locally by a small tokenizer for bash,
  Python, JavaScript, JSON and a generic fallback. Everything is built from DOM
  text nodes and spans; agent output is never interpreted as HTML.
- Internal Vibe links (`#/settings`, `#/project/<name>/...`, `#/agents/<name>`,
  ...) are rendered as navigation chips (buttons) and navigate in the dashboard
  via `NV.navigate`; each link keeps its own target even when a paragraph
  contains several links. External links open in a new tab.
- A `[Denken]`/`[Thinking]` line is filtered client-side as a second guard.

## AI-assisted UI functions

- Existing AI-assisted entry points run through the chat when it is available:
  the verify-script suggestion in the project verification settings and the
  "draft with agent" step of the project assistant.
- All of these flows use the global Vibe agent (role `vibe`) only. The
  project-local `AGENT` in `.vibe/project.env` never selects the assistant
  agent; it belongs to the work-package runner.
- The chat shows the running task, and when the reply is complete an apply
  button transfers the proposal (preferring the last code block) back to the
  originating field. The old backend job remains the fallback when the chat is
  not available.
- The chat is a global overlay above the edit and context panels, so an AI
  assist started from a form in the edit view stays visible and usable while
  that form remains open.

## Limits

- Messages are limited to 8000 characters, jobs time out after 300 seconds by
  default (configurable via `VIBE_CHAT_TIMEOUT`, still a total time limit from
  job start; see Agent jobs), and a session has at most one running job. A
  locally owned running job can be cancelled explicitly through the API or the
  chat UI; a recovered running job of another or older process remains running
  and blocking and is not cancellable from this dashboard (GH-472 ownership
  limit, see Agent jobs). A stop that cannot be confirmed keeps the job
  `running` and blocking with `job.stop_failed`, so no replacement job starts
  on the same session while an old leader might live. Stop confirmation uses
  the leader's `wait()` and the empty process group; on the sandbox path
  kernel PID-namespace termination cleans up descendants, while without the
  sandbox the job's process group is stopped with SIGTERM/SIGKILL and the
  dashboard process is a best-effort child subreaper (see
  [Garantien und Grenzen](#garantien-und-grenzen)); descendants with their own
  session are an explicit boundary and proving that no process survives is a
  non-goal. There is no userspace `/proc` or pidfd process-tree tracker. If the
  leader exit or empty group cannot be confirmed the job stays blocking instead
  of claiming a terminal state. A failed stop stays `stop_failed` and blocks
  replacement without automatic signal retries; the single lifecycle thread
  only observes a later leader exit and empty group and finalizes per a
  non-empty recorded stop reason (a stop whose persistence failed before any
  signal keeps an empty reason and never auto-finalizes), while an explicit
  cancel can take over and retry the failed stop. Lifecycle thread start
  failures and unexpected lifecycle exceptions fail closed by synchronously
  stopping the leader (terminal `error`/`job.failed` when confirmed, otherwise
  blocking `stop_failed` with no lifecycle handle).
- Chat session and job files are written through the shared storage layer,
  which requests atomic replacement and owner-only permissions (`0600`); actual
  enforcement depends on the filesystem and is not guaranteed on FUSE/NTFS.
  Prompts and model credentials are never returned by the API.
- The chat does not run Vibe commands on its own; it can only do what the
  configured Vibe agent is allowed to do.
- Parallel dashboards for the same runtime are not supported: the chosen
  single-dashboard path uses the runtime `flock` instead of a multi-dashboard
  lease. Supporting parallel dashboards requires a separate decision and
  ticket.

## History

- `GH-278` introduced the floating support chat, its session store, the chat API
  and the routing of existing AI-assisted fields through the chat.
- `GH-280` made every AI-assisted flow use the global Vibe agent only (never the
  project `AGENT`), corrected the missing-agent message, and moved the chat
  above the edit and context panels so assists started from a form stay usable.
- `GH-282` added the position and full-screen toggles with persisted layout
  preferences and turned internal assistant links into navigation buttons
  (project and agent views included); it also fixed a closure bug that made
  several links in one paragraph share the last parsed target.
- `GH-284` gave the agent a capability hint before the unchanged user text: it
  now knows how to ask interactive questions through `vibe ask` and how to
  navigate the dashboard with `[Label](#/route)` links. The hint goes only to
  the harness process, never into the session file.
- `GH-307` runs the chat job inside the assistant sandbox and records its tool
  events and denials in the audit log.
- `GH-342` refreshes the launcher availability while the dashboard stays open,
  so a newly assigned or externally changed global Vibe agent shows the entry
  point without a page reload.
- `GH-462` persists the sent user message before the agent job starts and keeps
  the active chat session across a page reload, so the message stays visible
  and polling resumes while the answer is still running.
- `GH-471` passes the standard proxy variables into the sandboxed chat job so
  the model provider is reachable through the host proxy, while host secrets
  stay excluded and proxy credentials are redacted in the audit log.
- `GH-472` persists the chat job state under `<runtime>/chat/jobs/<id>.json` so
  terminal states and their localized codes remain visible after a dashboard
  restart or from a fresh process reading the same runtime; monotonic
  generations, ordered writes, per-session start serialization, owner/agent
  identity checks with zombie-aware dead-owner-plus-dead-agent recovery,
  surviving process-group blocking, confirmed leader+group termination for
  initial-persistence fail-closed and cancellation with unconfirmed blocking
  keep stale states from hiding or overwriting newer ones, and pruning removes
  the job file with its session.
- `GH-473` makes the job timeout configurable through `VIBE_CHAT_TIMEOUT`
  (default 300 seconds, explicit argument wins, invalid values fall back to the
  safe default, total limit from start) and propagates it literally from
  `vibe ui start` into the dashboard session including stale tmux-server
  override; exposes `timeout`, `timeout_source`, `started`, the last tool
  name/timestamp as `progress` (without arguments or results) and `can_cancel`
  in the job metadata and public view; rejects cancellation of recovered
  running jobs with `chat.job_not_cancellable`; ignores non-string tool fields
  in progress; and shows localized progress with live elapsed time, an explicit
  cancel button only for locally cancellable jobs plus the localized hint and
  error state in the chat UI.
- `GH-474` hardens chat job stops against the sandbox's `--new-session`
  process tree: POSIX descendants, captured group members and inherited
  job-token descendants are tracked via `/proc` with start times from spawn,
  with the token explicitly passed through bwrap `--setenv` after
  `--clearenv`; same-UID vanish during a token scan invalidates the pass and
  the bounded confirmation fails closed blocking on persistent churn (no
  kernel namespace/cgroup backend here); real PIDs are signalled atomically
  via pidfd (never numeric
  `killpg`/check-then-`kill`), confirmed and escalated to SIGKILL, with
  fail-closed blocking when the tree is unreliable, `/proc`/pidfd is absent
  or partially unreadable, or stop persistence fails; foreign processes stay
  untouched; persisted `stop_reason` and `agent_tree` (including explicit-null
  and token handling) keep orphan reconciliation/replacement blocked while
  old descendants are observable through tracked PIDs or the token; natural
  monitor completion and stream errors wait for the bounded userspace
  tree-gone check; timeout and cancel share stop-pending coordination and a
  watcher finalizes later confirmed exits; late text and session writes after
  stop are suppressed; unconfirmed stops stay blocking `running` with
  `job.stop_failed` and `params.reason`; and replacement jobs are rejected
  while the old tree cannot be confirmed gone. A descendant that clears its
  inherited environment is outside this userspace discoverability.
- `GH-541` keeps the floating chat clear of the right-side context panel so it
  no longer covers the ticket detail controls, including the delete button.
- `GH-475` keeps the open chat polling a session after a terminal job
  (background/transitional phase, then slower cadence), adds the separate
  localized background status, immediate refresh on window focus and visible
  `visibilitychange`, and automatic rendering of late persisted replies with a
  clickable localized refresh hint while preserving the timeout/error status.
- `GH-476` records the chat job lifecycle in the assistant audit log:
  `job_start` with timeout and source, sandbox `allow`/`deny` when the
  assistant sandbox is applied or fails closed, and exactly one terminal
  `job_end` with state, code, non-negative duration and short reason for done,
  exit, stream/spawn/sandbox failure, timeout and cancel; stream error entries
  carry job ID and chat session, and prompts, argv and credentials stay out of
  the log.
- `GH-477` separates question-card answers for a waiting run/preflight agent
  from chat-assistant messages: run-origin questions show a visible run-agent
  badge, target note and run-log link before answering, and a successful
  answer shows a persistent status notice with the run-log link in the
  questions area without sending to `/api/chat` or adding an assistant message.
  The shared question card in the inbox and activity view shows the same
  markers.
- `GH-566` starts chat job processes from a persistent daemon spawn thread in
  `vibe_chat` instead of the short-lived HTTP request handler thread, so the
  sandbox's `--die-with-parent` no longer kills the job with `-9` when
  `POST /api/chat` returns; the job keeps running until completion, timeout or
  cancel, and the dashboard process exit still ends it. An `os.register_at_fork`
  child callback resets the spawn queue, worker and lock, so a forked child
  neither inherits a held lock nor executes requests queued before the fork.
- `GH-568` records the binding architecture decisions and the chat job state
  model in the ADR
  [Chat job lifecycle](../../adr/chat-job-lifecycle.md): timeout ends the job
  without reattach and is a total limit from start, one dashboard per runtime
  with ownership used for crash recovery only, optional best-effort sandbox,
  the six logical states and allowed transitions (`running`, `stopping`,
  `done`, `error`, `cancelled`, `stop_failed`) and schema version 1 of
  `chat/jobs/<sid>.json`. No code changed in this package.
- `GH-569` replaces the userspace `/proc` process-tree tracker on the sandbox
  path with leader-based stop and kernel PID-namespace termination: SIGTERM/
  SIGKILL to the `bwrap` leader and confirmation via `wait()`, no pidfd or
  `/proc/<pid>/environ` token scan, no `agent_tree` job field and no job token
  propagation; containment without the sandbox was left to follow-up R-2.
- `GH-570` implements the unsandboxed fallback (R-2 variant B): jobs stay in
  their own process group, cancel/timeout signal both the leader handle and the
  process group with SIGTERM/SIGKILL escalation, and a stop is terminal only
  after the leader exit and an empty process group are confirmed (including
  reaping adopted zombies). The dashboard process enables Linux
  `PR_SET_CHILD_SUBREAPER` best effort at startup and collects/reaps adopted
  orphans after the leader ends without touching baseline children or other
  active jobs. Descendants with their own session are an explicit boundary, an
  optional `systemd-run --scope`/cgroup stop is not implemented, and proving
  that no process survives remains a non-goal; see
  [Garantien und Grenzen](#garantien-und-grenzen).
- `GH-571` implements R-3 (one owner, one schema): job files are schema version
  2 with exactly the contract fields and a single migration
  (`_migrate_job_record`) that accepts historical v1/partial files, drops
  `agent_tree` and unknown fields, normalizes huge/non-finite numeric values
  safely, and treats unsupported schema versions as unreadable while refusing
  starts and writes without overwriting the preserved file or resetting its
  generation; writers normalize before ordering and always emit
  `schema_version=2`. The dashboard acquires a process-lifetime exclusive
  `flock` on `<runtime>/runtime.lock` in `prepare_runtime`, which is the
  deterministic conflict source for a second dashboard; without `fcntl` the
  live-owner check still refuses a second dashboard, and orphan recovery fails
  closed. `web.lock` still serializes short owner-file updates, and dead owners
  are taken over because the kernel releases the lock. `_reconcile_orphan` has
  one rule: a persisted running record is reconciled to `error`/`job.failed`
  only when no foreign process holds the runtime lock, no matching local job
  exists, and the agent leader/group is gone (preserving `stop_reason`); the
  replacement dashboard's own lock does not protect non-local old jobs, and
  owner fields no longer decide.
- `GH-572` simplifies stop coordination (R-4): the owning job has one logical
  `state` field (`running`, `stopping`, `stop_failed`, `done`, `error`,
  `cancelled`) plus `stop_reason` instead of process-local status flags; the
  persisted job file and public view project `stopping`/`stop_failed` to
  `state="running"`. One lifecycle thread per job replaces monitor, watchdog and
  failed-stop watcher and waits on process end, timeout and the stop event with
  `threading.Event.wait(timeout)`. A failed stop stays `stop_failed`, blocks
  replacement and spawns no watcher; cancel can take over an inactive failed
  stop with its own per-attempt completion event, and a later confirmed leader
  exit is finalized by the same lifecycle thread without another signal only
  when a persisted/signaled stop left a non-empty `stop_reason` (failed
  persistence restores the previous reason and never auto-finalizes). Reads are
  bounded per lifecycle turn, lifecycle start/unexpected failures fail closed,
  and cancel uses the synchronous fallback when no lifecycle handle exists.
  Late text/session/progress/audit events are discarded at the single central
  gate `_event_gate`. The binding lock order is documented at the module head.
- `GH-574` binds the chat UI to the ADR state model (R-6): the public job view
  adds the derived logical `status` field (always one of six states; empty,
  missing or unknown persisted states normalize to `error` while the
  compatibility `state` preserves the raw value and the schema is unchanged),
  and the status line uses it for `data-state` and one localized text per
  state (including `stopping`, `stop_failed`, `done` and `cancelled`). The
  cancel button is shown in `running` and `stop_failed` when `can_cancel`
  permits, with `Erneut abbrechen` / `Cancel again` retrying the failed stop;
  sending is disabled for the busy states and enabled for terminal states.
  Session polling runs only in `running` or `stopping` and performs exactly one
  completion refresh after the transition to a non-active state; a saved-open
  boot uses the applied boot response without a second session GET; the
  removed `GH-475` background status, late-reply refresh hint and
  focus/`visibilitychange` session refresh are gone.
