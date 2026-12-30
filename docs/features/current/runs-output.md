# Agent runs and the output view

Status: current as of 2026-12-29 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

A run executes a work package through the selected harness in tmux and is recorded for CLI and dashboard control.

## Registry and lifecycle

- `vibe run <project> [agent]` starts a detached tmux session running the
  package runner. The session ends when the runner exits (`F10`). New runs
  use the shared effective tmux namespace (explicit non-empty `TMUX_TMPDIR`,
  otherwise `<runtime>/tmux`) and record it as `tmux_tmpdir` in the run
  record; inherited `TMUX`/`TMUX_PANE` are removed from managed tmux calls
  (GH-478). `vibe runs list`, `vibe runs prune`, `vibe stop`, attach, and
  session overview probe a record in its recorded namespace when the caller
  environment differs; records without the field keep the previous behavior.
  Run sessions also carry `VIBE_RUNTIME` and `VIBE_PROFILE` alongside
  `VIBE_MANAGED`.
- A run ID is `<run-key>-YYYYMMDD-HHMMSS-<six hex characters>`. Colliding
  normalized project names receive a path fingerprint (`bin/vibe_runs.py`).
- `<runtime>/runs.json` keeps the last 100 entries. States are `starting`,
  `running`, `finished`, `stopped`, `paused`, `failed`, `ended`, and `blocked`;
  `ended` means an unexpected end and is displayed as aborted.
- The effective run state is the single display rule for a registry state
  plus the tmux session probe (`vibe_runs.effective_run_state`): a live
  session keeps the registry state, a registry-live entry whose session is
  gone reports `ended`, and an empty session name is unverifiable, so the
  registry state stays (GH-374). `vibe runs list`, `GET /api/runs`,
  `GET /api/run-state`, `GET /api/subagents`, and the ticket result card all
  apply it without rewriting the registry; only `vibe runs prune` and the
  pre-run cleanup change records. In `GET /api/run-state` and
  `GET /api/subagents` the `running` flag and the subagent/agent projection
  follow that same effective state, so an orphaned run no longer reports
  `running: true` next to `state: "ended"`; without a registry record the
  subagent endpoint falls back to the same tmux probe as `/api/run-state`,
  and `run_is_active()` keeps its register-authoritative meaning for gating
  (steer, continue, resume). The run pills (output view, project hero,
  project card, home card) share one label table
  (`NV_EVAL_STATE_LABELS`) instead of a binary running/stopped guess.
  Session rows (dashboard and `vibe sessions` list) render the effective
  label as well (`effective_state_label` from `session_overview`), while the
  raw `state` stays authoritative for `--aborted` resume selection (GH-374).
- `<runtime>/sessions.json` records harness sessions with a default limit of 5,
  a maximum of 100, and per-project overrides; `<runtime>/worktrees.json` tracks
  package worktrees, with a lock file serializing writes.
- The work package is the owner of a session assignment: valid harness session
  IDs are stored in `sessions` on the package record in
  `<project>/.vibe/tickets.json`, never derived from a display name. A session
  belongs to exactly one package of exactly one project; multiple sessions per
  package are allowed (GH-99). The flat `sessions` list of `GET /api/sessions`
  also includes sessions without a package assignment (subject to the session
  limit and filters); the `packages` field stays limited to stored package
  assignments, and the overview groups unassigned sessions separately.

## Control

- `vibe attach` joins the live session, `vibe logs` follows the run log, and
  each run also has a separate `.verify.log`. `vibe stop <project> [run-id]`
  stops only the selected Vibe-managed session, or the latest live run.
- `vibe pause <project> on` writes `<runtime>/<run-key>.pause-after`. The runner
  finishes the current package and starts no new one; the marker is one-shot.
  The dashboard's pause control explains that requesting a pause takes effect on
  the next run and switches to clearing an active pause.
- If `POST /api/run` fails because no agent holds the `vibe` role, the response
  is HTTP 400 with `error.code = "vibe_agent_missing"` and the unchanged CLI
  message *Kein Vibe-Agent definiert. In der Agentenverwaltung muss ein Agent
  die Rolle 'vibe' erhalten.* (detected by
  `vibe_cli.is_vibe_agent_missing_message`). The project hero opens a dialog
  showing that message with a primary *Agentenverwaltung öffnen* / *Open agent
  management* button that navigates to `#/agents`; *Abbrechen* closes it
  without changing anything (`GH-408`). In English UI, the known server
  messages for the missing Vibe agent and a non-startable sandbox are
  translated client-side (`No Vibe agent defined…`, `Sandbox cannot start`),
  while dynamic detail text stays server-provided (`GH-418`).

## Recovery, limits, and resume

- Before a run starts, live entries of that project whose tmux session is gone
  are marked `ended` with the note `extern beendet (Sitzung fehlt)`; other
  projects and unverifiable sessions stay untouched (`V-026`). `vibe runs prune`
  does the same on demand and never kills a session.
- An external `HUP`, `TERM`, or `INT` is logged with the signal and leaves an
  `ended` registry state.
- Quota and login failures always stop the run immediately. The former global
  `vibe limits stop|continue` setting was removed; a legacy `limits.json` is
  ignored and cannot change run behaviour (GH-99).
- `vibe sessions resume <project> --session <id> | --last | --aborted` starts a
  run with the recorded harness session after validating the ID (`AP19`, `F25`).
- Every dashboard *resume* action (overview session card, output view session
  row, output *continue* control, and the work-board ticket resume) opens a
  confirmation dialog before any run-start POST (`GH-450`). The dialog names
  the exact target work package (ID and title), states whether the existing
  session is continued (naming it) or a new session is started, shows the
  refusal message when no run would start, and offers an optional follow-up
  instruction. Cancelling closes the dialog without side effects. The button
  label and tooltip follow the actual mode: *Sitzung fortsetzen* when the
  existing session continues, *Nächstes Paket starten* when the next ready
  package starts in a new session, and disabled when no package is open. When
  the selected harness cannot resume, session rows render a disabled
  *Fortsetzen* button explaining that limitation.
- `GET /api/continue-preview?name=<project>[&session=<id>]` computes that
  mode, target package, effective session, and refusal message without side
  effects (it never writes project state or starts a run). The output *continue*
  control previews without `session` because its POST to `/api/continue`
  resumes the captured session from project state; session rows pass `session`
  to match `POST /api/sessions` (`action: "continue"`). `GET /api/sessions`
  entries carry `resume_mode` and `target_package` derived from the same
  selection using the currently selected harness; when `resume_supported` is
  false every entry reports `resume_mode: "unavailable"` and
  `target_package: null`.
- `POST /api/sessions` (`action: "continue"`) and `POST /api/continue` accept
  an optional `instruction` (trimmed, empty omitted, at most 4000 characters).
  It is passed to the run safely as base64 `VIBE_INSTRUCTION_B64` and appended
  exactly once to the prompt of the first package started by that run, labelled
  as *Anschluss-Anweisung*. Runs without an instruction keep an unchanged
  prompt; later packages in the same run do not repeat it.
- A run without an explicit resume request reuses the stored session of its
  work package when one exists (`vibe sessions for-package`). A new session is
  created only when no stored session can be continued or a restart was
  requested explicitly (GH-99).
- On successful completion of a work package, its usage is flushed to persisted
  package costs first, then all assigned sessions and their assignments are
  removed. Pause, abort and failed runs never trigger this cleanup (GH-99).
  `finish_closed_package` also records the closed package ID in
  `<project>/.vibe/tmp/closed-pending.json` so the overview can show it as
  closed until the store record is done; reselecting that package through
  `select_item` removes only its own ID from the marker.

## Questions and subagents

- `vibe ask`, `vibe questions`, and `vibe answer` manage question records. The
  dashboard mirrors them at `/api/questions` as a banner, header counter, bell
  entry, and mailbox in the right-side panel; answers are inline and require no
  page reload (`F16`). Autonomous mode lets the agent decide and document it.
- `task`/`subagent` events from opencode are captured per child session into
  `<log>.state.json`, with a 64 KiB output tail per entry (`B11`, `B12`).
- The state file keeps the lifecycle apart (GH-104): `subagents` is the
  active list only, while `history` holds retired entries with their output.
  Both lists are bounded; the history keeps the newest 50 entries.
- A subagent leaves the active list at its own terminal event
  (`completed`, `error`, `failed`, `cancelled`, `canceled`), including
  opencode background subagents whose metadata status ends the run and Pi
  `tool_execution_end` events. The retired entry moves to `history`
  immediately, so other concurrent subagents stay active. At the start of a
  new attempt in the same run, any leftover active entry from an earlier
  ticket is retired first; entries created within the current attempt are
  untouched.
- Later events of a retired child session revive that entry from `history`
  (`status=running`, `ended=0`) with its accumulated output intact. Sibling
  entries are not revived. Emitted log lines are never removed.
- `/api/subagents` returns the current subagent projection plus a `running`
  flag for the run. The flag, the active-list gate, and the `agent` field all
  follow the effective run state (GH-374): an orphaned run reports
  `running: false` with an empty list and no `agent` field, and an entry
  without a recorded model omits `model`. Entries carry `running`, `waiting`,
  `unknown`, or
  `completed` (GH-305): a child is only completed when its session proves it
  (terminal `outcome`, or `time.idle >= time.busy` with both timestamps), never
  merely because it is missing from `/api/session/active`. Child sessions are
  read page by page via `/api/session?parentID=…&limit=100` and `cursor.next`.
  Without a reachable server the captured entries stay visible as `unknown`;
  while the run is inactive the list is empty. `/api/subagent-output`
  returns the fuller output and also finds retired entries in `history` so
  their stored output stays retrievable. `/api/steer` sends an instruction to
  the opencode session prompt using Basic Auth (`F19`) and keeps resolving
  captured subagent sessions. `/api/stream` carries the live events.
- At the end of a run (finish or stop) all still-active entries are retired to
  `history`: `completed` for a normal finish, `cancelled` for
  stopped/ended/blocked, `error` for a failed run. The next attempt does not
  inherit them (`GH-305`, `GH-104`).
- The output view renders all four states (`läuft`, `wartet`, `unklar`,
  `abgeschlossen`). A single poll without an entry does not remove a card: it
  shows `unknown` for up to three consecutive absent polls, completed cards
  stay as history, and focus/expanded state survives status changes. Run end
  clears everything (`GH-305`).

## Output view

The output tab shows the live log with syntax highlighting and agent tabs. Main
log and subagent cards can be focused or enlarged, `Escape` clears focus, and
autoscroll follows until the user scrolls away (`AP14`, `AP16`, `AP20`, `B20`,
`F30`). In the Nova view the user's scroll position is held steady while new
lines arrive; following resumes only when the user scrolls back to the end
(`GH-88`).

The output tab also carries the result of a manual project check at the top,
above the overview, phases, and agent log. It shows state (running, passed,
failed, or none), exit code, start and finish timestamps, and the check log
(collapsed to the last 12 lines or fully shown). A failed check is visually
highlighted. The card polls `GET /api/verify` every two seconds and stays live
for later checks until the view is left; see
[Verification and checks](verification.md).

Nova arranges the output in two responsive grids styled with the shared design
tokens: the compact overview at the top and the large windows below (`GH-100`).
In the overview each agent row wraps inside its grid cell, and the column count
drops before a row falls below its readable minimum; the strip never scrolls
horizontally. Each main-agent window occupies its own full-width row; only
subagent windows share the grid below it, keeping the established 24rem
minimum per column. Both grids use the available width without a horizontal
scrollbar, and narrow views fall back to a single column with wrapped content.
The main summary row also shows the run's model from the registry instead of
a placeholder; the registry value comes from the team/project override
selection or, without one, from the agent's own default model, and only a run
recorded without any model keeps the placeholder (GH-374).

Every large output window has a definite height that changes only at layout
breakpoints and never grows with the amount of output; long output scrolls
vertically inside its window. Focus and “Alles anzeigen” still lift the fixed
height for the enlarged or fully expanded view. The redundant
“läuft / Hauptagent / Subagenten” status row is no longer rendered (`GH-88`);
agent name and run state remain visible in the summary rows and the main card.

The control row offers exactly one run action at a time (`GH-139`). While a
run is active (`starting`/`running`) only **Stop** is visible; for a stopped,
aborted, failed, paused, blocked or finished run — and when no run entry
exists — only **Continue** is visible. Continue keeps its session title; while
the run is active its hint describes sending *continue* to the running
session, and for a stopped run it explains that continuing resumes the last
run's session and starts a new run. It stays disabled without a recorded
session and shows that reason instead of the hint, and hides its hint together
with the button. Both actions use one compact shared minimum width and never
stretch across the control row.

## Entry points

- CLI: `vibe run`, `attach`, `logs`, `stop`, `pause`, `runs`, `sessions`
  (including `attach`, `for-package`, `finish-package`, `migrate`), `ask`,
  `answer`, `questions`.
- HTTP: `/api/run`, `/api/stop`, `/api/run-state`, `/api/verify`,
  `/api/subagents`, `/api/subagent-output`, `/api/steer`, `/api/questions`,
  `/api/sessions`, `/api/stream`.
- Files: `<runtime>/runs.json`, `<runtime>/sessions.json`,
  `<runtime>/worktrees.json`, `<runtime>/instances.json`,
  `<runtime>/<run-key>.log`, `<log>.state.json`,
  `<runtime>/<run-key>.verify.json`.

## Records

- Output view and subagents: [AP14](../AP14.md), [AP16](../AP16.md),
  [AP20](../AP20.md), [B11](../B11.md), [B12](../B12.md), [B13](../B13.md),
  [B14](../B14.md), [B20](../B20.md), [F19](../F19.md), [F24](../F24.md),
  [F30](../F30.md), [F32](../F32.md), [GH-88](../GH-88.md),
  [GH-100](../GH-100.md), [GH-104](../GH-104.md), [GH-139](../GH-139.md),
  [GH-176](../GH-176.md), [GH-305](../GH-305.md), [GH-374](../GH-374.md),
  [GH-408](../GH-408.md), [GH-418](../GH-418.md), [GH-478](../GH-478.md).
- Session/guard registry: [GH-478](../GH-478.md).
- Run registry, sessions, and questions: [V-015](../V-015.md),
  [V-016](../V-016.md), [V-024](../V-024.md), [V-026](../V-026.md),
  [F10](../F10.md), [AP19](../AP19.md), [F16](../F16.md),
  [GH-99](../GH-99.md).
