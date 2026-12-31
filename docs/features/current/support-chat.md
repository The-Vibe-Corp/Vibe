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
  composer, and a status line.
- The widget is styled with the Nova design tokens and follows light, dark and
  accent themes. The chat is fully localized (German source keys, English
  translations).

## Sessions

- Each conversation is one JSON file under `<runtime>/chat/<id>.json`.
- The last five sessions are kept; older ones are deleted automatically when a
  session is listed or created.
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
- Only one job runs per chat session. The job has a timeout and is stopped as a
  process group; a cancel action is available through the API.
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
- Every tool event and error of the job is recorded in
  `<runtime>/assistant-audit.jsonl` with the session ID, redacted arguments and
  result size; a failing audit write never stops the job.

## Questions and answers

- Open agent questions from `$VIBE_RUNTIME/questions` appear inside the chat.
- Each question renders its suggested options as buttons plus a free-text field
  when the question allows free text. Answers use the existing
  `POST /api/questions` endpoint (zero-based option index or text).
- Answered questions disappear from the chat and from the shared question
  banner/mailbox.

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

- Messages are limited to 8000 characters, jobs time out after 300 seconds, and
  a session has at most one running job.
- Chat session files are written with owner-only permissions through the shared
  storage layer; prompts and model credentials are never returned by the API.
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
- `GH-541` keeps the floating chat clear of the right-side context panel so it
  no longer covers the ticket detail controls, including the delete button.
