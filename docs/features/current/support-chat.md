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
  composer (with a cancel button shown while a job runs), and a status line.
- While a job is `running`, the status line shows the localized progress base
  (`Der Assistent antwortet …` / `The assistant is replying …`), the last tool
  name when one has been reported (` · letztes Werkzeug: <tool>` / ` · last
  tool: <tool>`) and the elapsed time since the job started
  (` · seit <N> s` / ` · <N> s elapsed`). The elapsed seconds are refreshed by
  the existing one-second timer while the chat stays open, not only when an API
  response arrives. Only the normalized tool name is shown; tool arguments,
  descriptions, paths and results never appear.
- The cancel button is visible only while a job is running and cancellable from
  the current dashboard (`job.can_cancel` is not `false`), and carries the
  localized label `Abbrechen` / `Cancel`. It triggers the same cancel action as
  the API (`action: cancel` for the active session); after the confirmed stop
  the status shows `Abgebrochen.` / `Cancelled.`, the button disappears and
  sending is enabled again (`GH-473`). A recovered running job of another or
  older process has `can_cancel: false`: the button is hidden and the running
  status appends the localized hint `Abbruch nur im startenden Dashboard
  möglich` / `cancellation only possible in the starting dashboard`. If the
  cancel action is rejected by the API (`data.ok === false`, for example
  `chat.job_not_cancellable`), the localized error is shown with
  `data-state=error` and kept across the one-second poll until a new send, a
  session switch or a successful cancel clears it.
- Session updates are not limited to `job.state === 'running'` (`GH-475`).
  While the chat is open with a session, it polls the session every second
  while a job runs, and after a job reaches a terminal state (`done`,
  `error`/timeout or `cancelled`) it keeps polling for a 30-second
  background/transitional phase and then on every fifth one-second tick while
  the terminal job stays bound to the session. A separate visible status
  element `[data-nv-chat-background]` shows the localized hint
  `Auftrag im Hintergrund – neue Antwort wird automatisch geladen.` /
  `Job in the background – new reply will be loaded automatically.` during the
  background phase after a timeout/error end state; it is hidden when no job
  exists, while a job runs and after the phase ends, and never replaces the
  localized error status, which stays visible with `data-state="error"` across
  further polling, late renderings, refreshes and reloads.
- Unchanged session polls only update session data, job and status; they do not
  replace the message DOM or reset `scrollTop`, so scroll position, selection
  and focus in the transcript survive terminal polling. Changed sessions still
  render and scroll to the bottom as needed.
- Window `focus` and `document` `visibilitychange` (while the document is
  visible) immediately fetch the active session when the chat is open with a
  bound job. Responses for a switched session are ignored, while an explicit
  refresh click always starts a fresh fetch. Starting a send, a session
  selection, a new session or a cancel invalidates older in-flight session
  polls (and the send result invalidates polls started during its POST), so a
  pre-mutation snapshot cannot overwrite the newer running/composer state.
- When a non-running job's session changes while the chat is open, new or
  changed messages (detected from the session `updated` value, message count
  and last message identity/content) are rendered automatically and a visible
  clickable `button[data-nv-chat-refresh]` shows the localized hint
  `Neue Antwort eingegangen – aktualisieren` / `New reply received – refresh`.
  Clicking it immediately fetches the active session, renders the result,
  scrolls to the bottom and clears the hint without re-showing it for that
  refresh. The hint is cleared on a new send, a session switch or a new
  session; normal completion of a running job still renders the reply and
  triggers the one-time assist completion refresh.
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
  from its start (not an idle timeout) and is stopped as a process tree; a
  cancel action is available through the API and through the UI cancel button.
  The timeout defaults to `JOB_TIMEOUT = 300` seconds. It can be configured
  with the environment variable `VIBE_CHAT_TIMEOUT`; valid values are positive,
  finite numbers (float parsing, surrounding whitespace tolerated), and
  precedence is explicit `start_job(..., timeout=...)` over a valid
  `VIBE_CHAT_TIMEOUT` over the default. An explicit argument keeps the minimum
  normalization `max(0.05, float(...))`. Invalid values (empty, non-numeric,
  zero, negative, NaN or infinity) are ignored and fall back to the safe
  default, so the environment can never disable the protective limit. When the
  limit expires, the whole process tree is stopped with confirmed SIGTERM/SIGKILL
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
- Job metadata (`id`, `chat`, `state`, `session`, `message`, `code`, `params`,
  `timeout`, `timeout_source`, `started`, `ended`, `generation`, `owner_pid`,
  `owner_instance`, `agent_pid`, `agent_pgid`, `progress`, `stop_reason`,
  `agent_tree`, without process or runtime objects) is written
  through the shared storage layer
  (`vibe_storage.write_text(..., mode=0o600)`) to
  `<runtime>/chat/jobs/<id>.json`. `timeout_source` is `default`, `env` or
  `argument`. The public job view returned by `_public`, `job_view`,
  `GET /api/chat` and `POST /api/chat` exposes `timeout`, `timeout_source`,
  `started`, `progress` and the boolean `can_cancel` in addition to the
  existing fields. `can_cancel` is `true` only for a `running` job with a local
  `JOBS` entry of the current process; persisted/recovered running jobs without
  a local entry and all non-running states report `false`. Legacy or partial
  job files without these fields get safe defaults
  (`timeout_source="default"`, `progress=None`, numeric `timeout`/`started`,
  `can_cancel=false`).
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
- Writes are serialized with the session writes under the store lock and then
  an additional per-session job-write lock. Each write re-reads the current
  persisted record and rejects a candidate that is not newer: a lower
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
  only one dashboard owner per runtime and refuses a second dashboard (`SPEC.md`
  start menu, `GH-479`); cross-process reading works at storage level, but a
  concurrent second dashboard is not supported.
- Concurrent job starts for one session (threads or processes sharing a runtime)
  are serialized through `vibe_storage.locked` on the dedicated lock path
  `<runtime>/chat/jobs/<id>.start.lock`, held across the running-state check,
  generation assignment, process spawn and initial state persistence. Inside
  the lock the start re-checks both the local entry and the effective persisted
  state and rejects a running job without spawning another process, using the
  same error as the local single-job guard. A terminal persisted job remains
  replaceable by a new job. If persisting the initial `running` record fails
  after the spawn, the start fails closed and no monitor or watchdog thread is
  started. The process tree is identified and persisted from job spawn, not
  only at stop: immediately after spawning, POSIX records descendants via
  `/proc` PPID traversal (robust `/proc/<pid>/stat` parsing with PID start
  times) plus members of captured descendant-led groups while such a group
  still has a live captured member. Each job also gets a random inherited
  token: `start_job` passes `VIBE_CHAT_JOB_TOKEN` in the child environment and
  explicitly forwards only that token through the assistant sandbox's
  `sandbox_env`/`bwrap_argv` construction as a `--setenv` entry after
  `--clearenv` (optional `job_token` parameter; other host variables remain
  excluded). Every scan additionally finds same-UID processes carrying that
  token in `/proc/<pid>/environ`; delayed forks that outlive their parent,
  including after reparenting into a new session and inside the sandbox, are
  added with their PID/start time while they remain observable through the
  inherited token or captured ancestry. A descendant that clears its inherited
  environment and leaves the captured ancestry is not discoverable by this
  userspace mechanism. This is necessary because the
  assistant sandbox invokes `bwrap` with
  `--unshare-pid --die-with-parent --new-session`: the inner `opencode`
  process gets its own session and process group, so a signal only to the
  leader's group can miss it. The job process is spawned from a persistent
  daemon spawn thread (`GH-566`), not from the short-lived HTTP request handler
  thread, so `--die-with-parent` (`PR_SET_PDEATHSIG`) only fires when the
  dashboard process itself exits, not when the request that started the job
  returns; spawn exceptions still propagate unchanged to `start_job`. A
  `/proc` snapshot with an unreadable or
  unparseable numeric entry (or an unreadable same-UID environ with a real
  command line) is treated as incomplete; a root that disappears, becomes a
  zombie or changes start time during capture marks the tracker unreliable;
  already vanished processes, zombies and transient freshly forked pre-exec
  children (empty cmdline/no fds) are skipped as not-yet-settled.
  Termination is bounded and confirmed for the leader AND its process tree:
  real captured PIDs are signalled atomically via Linux pidfd (`pidfd_open`
  plus start-time verification before and after open, then
  `pidfd_send_signal`), never via numeric `killpg` or check-then-`kill`; a
  start-time mismatch or any unreliability aborts the signalling pass without
  signalling, so a reused PID/PGID cannot hit a foreign process. The tree is
  re-scanned while members live, polled against a monotonic grace timeout
  after SIGTERM, escalated to SIGKILL, and polled again; zombie-aware
  confirmation requires two consecutive clean passes: each verifies tracked
  PIDs are gone, performs a fresh token/PPID scan and rechecks. Any same-UID
  process from the snapshot that vanishes (disappears, becomes a zombie or
  changes start time) during a token scan invalidates the pass regardless of
  its parent and forces another scan; the bounded retry fails closed as
  blocking when churn persists. Leader exit alone is not success while tree
  members survive; natural monitor completion and monitor output-stream
  errors wait for that confirmed tree-gone check (stream errors finalize
  `job.failed` only then), and an unreliable tracker stays non-terminal
  instead of claiming `done`, `job.exit` or `job.failed`. If complete tree
  membership cannot be established (leader missing/zombie at capture, `/proc`
  or pidfd unavailable/unreadable, partial `/proc` read error, unresolved
  churn, or an identity conflict), the operation fails closed: it stays
  non-terminal and blocking rather than claiming a confirmed stop. Because
  kernel namespace/cgroup containment is not available in this environment,
  this confirmation is userspace `/proc`-based; persistent ambiguity remains
  blocking rather than terminal. Before every signal the refreshed
  tree identity and stop state must be persisted; a failed write aborts the
  stop before any signal and leaves the job visibly blocking
  (`job.stop_failed`). Only after confirmed tree stop does the local job
  become terminal `error`/`job.failed` with message and parameters (and a
  best-effort terminal write avoids a lingering running file), so the next
  start can retry. If termination cannot be confirmed, the local job stays
  `running` (blocking, without a retryable `job.failed`), and a subsequent
  start is rejected. Fake handles without PIDs keep the handle-only
  `terminate`/`kill` path; real PIDs on non-POSIX systems or without pidfd
  receive no signals and fail closed as blocking. On filesystems without
  working `flock`, this serialization is best effort like the rest of
  `vibe_storage`.
- Orphan recovery uses both the owner identity and the agent child. A persisted
  `running` job whose `owner_instance` equals the current process image is
  never reconciled and keeps blocking. A different nonempty `owner_instance`
  (including the same PID after an `execv` restart) counts as a gone owner
  image; a legacy record without `owner_instance` counts as unknown owner and is
  only considered gone when `owner_pid` is known and dead. In those gone-owner
  cases, reading the job via the effective lookup or starting a job reconciles
  it to terminal `error` with code `job.failed`, a nonempty fallback message,
  parameters (`owner exited`) and an end timestamp, persisted at the same
  generation, only when the agent is not alive (`agent_pid` is 0, or both its
  leader and its POSIX process group `agent_pgid` are gone). Agent liveness is
  zombie-aware: an exited but unreaped leader does not count as alive; on POSIX
  it is reaped with `waitpid(..., WNOHANG)` when it is our child, and an
  unreaped zombie is detected via `/proc/<pid>/stat` state `Z` even when it is
  not our child. Even after the leader is reaped or dead, a surviving group
  (`os.killpg(agent_pgid, 0)`) keeps the agent alive, such as a grandchild
  ignoring SIGTERM in the session's process group. Thus an `exec` restart with
  the same owner PID reconciles an exited agent child even if no one called
  `wait()`, while a surviving group member blocks replacement until it exits.
  `job_view` never terminates a surviving child. A legacy `running` job with
  missing/unknown owner (`owner_pid` 0 or still alive) also remains `running`
  and blocking. New job records carry `stop_reason` and a persisted
  `agent_tree` (`reliable`, `root_pid`, `root_group`, `pids` as
  `[pid, starttime]` pairs plus the inherited job `token`), written already at
  spawn and refreshed before any stop signal. Orphan recovery keeps a
  `running` record blocking whenever that tree is unreliable, the key is
  present but null/invalid, any listed PID with matching start time still
  lives, or the job token still appears in a same-UID process environment; a
  record with a nonempty `stop_reason` but no usable tree also stays blocking.
  Only legacy records without the `agent_tree` key and without a stop reason
  keep the old leader/group-only recovery. This keeps a second process from
  reconciling and starting a replacement while a tracked or token-bearing
  new-session descendant of the old job is still observable, including a
  delayed fork that appeared after the persisted snapshot and owner loss
  before any stop request. It does not cover a descendant that cleared its
  inherited token and left captured ancestry; confirmation remains a bounded
  userspace `/proc` check rather than kernel-enforced containment.
- Cancellation and timeout use the same confirmed tree termination. Both
  atomically record a stop reason (`cancel` or `timeout`) under `JOBS_LOCK`
  before any signal, so the monitor cannot finish the job early as `done` or
  `job.exit`, and late output/session/progress events after the stop was
  requested are neither persisted nor appended to the transcript. Only after
  `_stop_confirmed` confirms the leader and the whole captured tree are gone
  does the job become `cancelled`/`job.cancelled` (cancel) or
  `error`/`job.timeout` (timeout). If termination cannot be confirmed, the job
  stays `running` and blocking and exposes the failed stop as
  `code="job.stop_failed"`, a non-empty message and
  `params={"reason": "cancel"|"timeout"}` in the public view and persisted
  record; no terminal `job.cancelled` or `job.timeout` is persisted, and
  replacement starts are rejected without spawning. A cancel request for a
  locally running job remains retryable and can take over an inactive failed
  timeout stop; a watcher finalizes a later confirmed exit according to the
  stored stop reason (only for a reliable tracker), even if the monitor thread
  already exited during the active stop. The session-capture write is
  serialized under `JOBS_LOCK` with the stop check, so a late `session` event
  cannot overwrite the stored opencode session after cancel/timeout returned.
  Live process ownership remains with the starting process: a restarted or other
  process can read the persisted running or terminal state, but it cannot
  cancel a job owned by another process or a live job. `POST /api/chat` with
  `action: cancel` rejects such a recovered running job with `ok: false`, the
  stable code `chat.job_not_cancellable` and the German fallback message
  `Dieser laufende Auftrag kann nicht von diesem Dashboard abgebrochen werden.`
  (without any job it stays `chat.no_job`); local running jobs are cancelled as
  before, and no cross-process kill is attempted (scope exception; the GH-472
  ownership limit remains). An unknown-owner stale
  `running` record cannot be replaced by a new job; a dead known owner (or old
  owner image) with a dead leader/group is reconciled as described above. PID
  reuse is a remaining limit of the liveness check: a reused PID or process
  group can make a dead owner/agent look alive and delay reconciliation, which
  is why the deterministic `owner_instance` covers the same-PID `execv` case.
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
  on the same session while an old process might live. The tree stop relies on
  Linux `/proc` and pidfd; where those are unavailable for a real process PID
  the stop fails closed and stays blocking instead of claiming a terminal
  state. A failed reliable stop leaves a daemon watcher polling until the tree
  disappears or the job becomes terminal.
- Chat session and job files are written through the shared storage layer,
  which requests atomic replacement and owner-only permissions (`0600`); actual
  enforcement depends on the filesystem and is not guaranteed on FUSE/NTFS.
  Prompts and model credentials are never returned by the API.
- The chat does not run Vibe commands on its own; it can only do what the
  configured Vibe agent is allowed to do.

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
