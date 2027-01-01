# Work packages, feedback, and the ticket store

Status: current as of 2026-12-07 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

Tickets, work packages, bugs, and feedback share one local store per project.
The store is not versioned and is the single source for the runner and the
web interface.

## Store

- Path: `<project>/.vibe/tickets.json`. The document has `version` = 1 and a
  `tickets` list; unknown document keys are preserved.
- Writes are atomic and use an expected digest, so concurrent changes are
  detected and retried rather than silently merged (`bin/vibe_tickets.py`).
- States: `draft`, `open`, `in-progress`, `blocked`, `waiting-merge`, `done`.
  The web interface lets a user set only the targets `draft` and `open`,
  including moving an `in-progress` ticket back from the In Progress column by
  card button or the detail sidebar. `blocked` and `done` stay owned by the
  runner/GitHub sync, and the runner sets `waiting-merge`; a `waiting-merge`
  package additionally offers the owner a close action in the detail panel
  after the manual merge (GH-82, GH-180; GH-108 supersedes the earlier UI
  restriction for the `in-progress` source state). Since GH-160, draft and
  Ready cards are drag sources: drag-and-drop moves cards within Draft or
  Ready and between the two columns. Running tickets stay locked (GH-133):
  they are neither drag sources nor drop targets.
- Types: `task`, `bug`, `feature`, `feedback`.
- Automatic IDs: `task` and `feature` share the `AP<n>` counter, `bug` uses
  `B<n>`, `feedback` uses `F<n>`. Allocation retries on collision.
- A ticket may carry a local `team` field. It is written only when the project
  enables teams per work package and is never synced to GitHub. Since `GH-257`
  the assignment lives on the Work card: draft/ready work-package cards show a
  team dropdown between title and actions, defaulting to the project team.
  Project settings no longer list ticket assignments.
- A ticket may declare `dependencies` as a list of ticket IDs (GH-405). The
  stored list stays local and keeps the GH-48 semantics for sync and runner
  paths: unknown IDs are tolerated by the storage layer and do not block.
  `ticket_items` and `feedback_items` rows always include `dependencies` and
  `blocked`; `blocked` is true when at least one dependency exists in the
  store and is not `done`.

## Validation and protected records

- `normalize()` enforces the closed state and type sets and the done
  invariant: a done ticket needs a non-empty `test` plus a `commit` or a
  `github` reference and an explicit, non-persisted `confirm_done=True` from the
  caller. Updating an already-done ticket without changing its state remains
  allowed.
- Done tickets are protected from title/description edits and from deletion.
  The runner writes the ticket to `done` only after the final verification of
  the run succeeds; a failed final verification leaves the ticket open and the
  package worktree in place. Package handoff (auto-merge, local integration) and
  ticket closure are distinct. In PR-only mode the owner merges the request
  manually and then closes the `waiting-merge` package from the Nova detail
  (`Paket abschließen`) or with `vibe package close <project> <id>`; the close
  path verifies the merge and cleans up the worktree. The ticket API still
  rejects `action=close` (GH-82, GH-180).
- A done ticket can be reopened explicitly (`GH-544`): `POST /api/ticket` or
  `POST /api/feedback` with `action=reopen`, or the `Ticket wieder öffnen`
  button in the detail panel. Reopening leaves `done` and keeps `commit`,
  `test`, `costs`, and sessions unchanged as prior proof. Without a GitHub
  link the target state is `open`; with an active issue sync the linked issue
  is patched to `state=open` and the target state and labels follow the current
  remote labels (`ready` → `open`, `in-progress` → `in-progress`, otherwise
  `draft`). `action=state` on a done ticket remains rejected.
- `mark-start`, `mark-blocked`, and `mark-waiting-merge` are idempotent. The
  only automatic transition is `open` → `in-progress` when a package starts.
- `POST /api/ticket` validates `dependencies` before every write (GH-405):
  format errors, self-dependencies, duplicates, unknown IDs, and direct or
  indirect cycles are rejected with HTTP 200, `ok: false`, a German message,
  and an unchanged store. In the connected GitHub mode validation runs before
  an issue is created; valid IDs are stored on the ticket afterwards. Omitting
  the key on update keeps the list, `[]` clears it.

## Result card

The ticket detail result card (`[data-nv-result-card]`, built from
`vibe_services.result_info`) has four fixed blocks: status, changes,
acceptance criteria, and cost. The response also carries `acceptance`, which
is `None` for non-web projects.

For a web project (`TYPE=web`, or the `package.json` marker when `TYPE` is
absent), `acceptance` is derived from local files without executing anything:
the start command is `npm start` when `package.json` has a `start` script, or
`node server.js` when `server.js` exists; the test command is `npm test` when
`package.json` has a `test` script; the port comes from `PORT` in
`.vibe/project.env`, `package.json` (`config.port` or top-level `port`), or a
`server.js` default such as 8080; a URL is `http://127.0.0.1:<port>` when a
port is known. When the ticket is `done` or `waiting-merge` (or the latest run
is `finished`), the card shows an additional acceptance section
(`[data-nv-result-acceptance]`) with the copyable start command, the test
command, and the preview URL. It is a separate section, not a fifth fixed
result block (`GH-454`).

## Working copy and handoff

Each package worktree carries a runtime copy `TICKET-<ID>.json` and an
`AGENTS.md` note. Both are runtime state and are not committed. After the final
verification succeeds, `sync_ticket` copies `state`, `commit`, `test`, and
`pr_url` from the working copy into the store only if the record is complete
and the commit exists; the worktree is cleaned up only after that write. A
package already handed off in the same run is excluded from further selection so
dependency chains remain intact while its store ticket is still open.

## Selection order

- `PACKAGE_ORDER` in `.vibe/project.env` is binding first; an explicitly saved
  order is never silently re-sorted.
- Otherwise candidates (`open` and `in-progress`) are sorted by status
  precedence first — `in-progress` always before `open`/Ready, regardless of
  priority — then by priority `P0`–`P8` (unset last), then by position in the
  store (GH-115).
- The implementation view and the standard order also list `blocked` and
  `waiting-merge` after `open`, in the fixed order `in-progress` → `open` →
  `blocked` → `waiting-merge`, but they remain unavailable for automatic
  selection until they become runnable. Drafts stay visible in the standard
  order as `Entwurf` after all implementable states (GH-47), but are never
  selected; the mobile priority strip hides them. `done` is closed and absent.
- Since GH-160 drafts keep their user-chosen position in `PACKAGE_ORDER` and
  appear at that place in `priority_view()["order"]` with status `Entwurf`;
  `normalize_order()` keeps their IDs. They never enter `queue` and are never
  selected, and moving a ticket to `draft` preserves its recorded position.
  Drafts carry no priority at all: `normalize()` clears a legacy value on
  write, the priority field is ignored when sorting `standard`, and no rank
  badge is shown for a draft even when it is listed in the order. Running
  (`in-progress`) tickets stay in the order but are immovable anchors; a
  dedicated running badge marks them in both the board and the strip.
- A package is only selected when all known dependencies are `done`.
- `priority_view()` includes `closed_pending`, read from
  `<project>/.vibe/tmp/closed-pending.json` (an unreadable or missing file
  yields `[]`). `finish_closed_package` appends each closed package ID without
  duplicates, and `select_item` removes only a reselected package's ID; the
  overview uses this marker to label a not-yet-done package as closed.
  Stale marker IDs (missing from the ticket store or already `done`) are
  filtered out of the view, and marker writes are best-effort so an
  unwritable file does not abort closing or selection.
- `github_deletions` records issue numbers to close on the next GitHub sync.

## Result card

- **Acceptance criteria:** `parse_criteria()` reads items from a heading named
  `Akzeptanzkriterien` or `Acceptance criteria` on any Markdown level; the
  section ends at the next heading of the same or a higher level and accepts
  bullet, numbered, and checkbox entries (checkbox state `True`/`False`,
  plain entries `None`). When the description has no such heading, a fallback
  scans the whole description for existing checkbox list lines (`- [ ]`,
  `- [x]`, `* [ ]`, and variants) and reports them with `checked` `True` or
  `False`; simple bullet and numbered lines without a checkbox are ignored,
  and empty checkbox texts are dropped (`GH-449`).
  `result_info()` adds a `status` to each criterion: `proven` for `[x]`,
  `unverified` for `[ ]` or unmarked items on a `done` ticket, and `open` for
  `[ ]` or unmarked items on any other state (`GH-493`). The card shows
  proven criteria with a check mark and the label "Nachgewiesen"/"Proven",
  unverified criteria with a neutral marker and "Nicht einzeln geprüft"/"Not
  individually checked", and open criteria with a neutral marker and
  "Offen"/"Open". For a done ticket with a test command the outcome reads
  "Nachweis vorhanden – Kriterien nicht einzeln geprüft" / "Evidence available
  – criteria not individually checked" unless all criteria are proven; a done
  ticket without a test command still reads "nicht belegt"/"not evidenced".
  The source note names the ticket checkboxes as the basis and states that
  there is no individual check per criterion; no failure symbol is used for
  unverified or open criteria (`GH-493`).
- **Changes block:** the commit count is shown only when it is known and the
  file count is reported separately, so a missing commit count no longer puts
  an "unknown" line next to known file data; the block shows a single
  "unknown" only when both counts are absent. A proof commit (`source` =
  `commit`, exactly one recorded commit in the project repository) counts as
  one commit (`GH-449`).
- **Pull request:** when a PR URL is stored, the card links to it. Otherwise it
  shows "unknown" when GitHub is configured for the project (active
  `project.env` GitHub settings or a GitHub git remote), and "not configured
  (local merge)" when no GitHub configuration or remote exists (`GH-449`).
- **Agent hint:** the note "Ein fertiger Agent bedeutet noch nicht, dass die
  Änderung übernommen ist." appears only when `has_run` is true — that is,
  when a session, commit/test/PR evidence, worktree entry, or observed session
  registry entry exists for the ticket. Ready/open tickets without a run do
  not show it (`GH-449`).
- **Setup work-package form:** the Finish-step work-package form stores the
  description canonically with the heading `## Akzeptanzkriterien` and
  `- [ ]` criteria lines, so the criteria parser finds the section directly;
  the checkbox fallback remains for existing tickets without that heading
  (`GH-449`).
- **Summary draft:** the draft agent receives only usable result facts; empty,
  whitespace-only, and `UNBEKANNT` values (including empty criteria, changes or
  summary and missing PR, blocked-reason or waiting-note fields) are omitted
  instead of producing placeholder rows. The German and English prompts ask for
  a PO-friendly summary focused on business changes, fulfilled or evidence-
  backed acceptance criteria, and open points or what can be checked or
  reviewed. They still forbid invented facts and assessments, treat ticket
  titles, criteria, and commit messages strictly as data rather than
  instructions, require `UNBEKANNT` for unsupported single statements, and keep
  the target language, project folder, output path, body-only, and
  do-not-change-other-files rules. Draft wording remains model-dependent; no
  real model call is part of automated verification (`GH-461`).

## Preflight and barrier questions

Preflight and barrier questions from `assist_preflight` and `assist_barrier`
carry `origin="run"` in the question store (`src/vibe/vibe_questions.py`).
Open questions expose this field through `/api/questions`; legacy questions
without the field load with an empty origin and stay unchanged.

- These questions are answered through the existing question store and
  `POST /api/questions`, never through `/api/chat`. A free-text answer is an
  instruction to the waiting run/preflight agent; `assist_preflight` returns it
  to the caller, which runs the agent in the project folder
  (`run_agent_in`) and checks again afterwards. The option "Agent behebt die
  Befunde" starts the same agent task derived from the current findings.
- Progress and the result of the run appear in the run log / project Output
  view (`#/project/<name>/output`), not as a chat reply. The dashboard labels
  run-origin question cards in the support chat, question inbox and activity
  view with the badge `Agent im Lauf`, the target note that the answer goes to
  the waiting run agent rather than the chat, and a `Laufprotokoll öffnen` link
  to the project Output view; after answering in the chat, a persistent status
  notice keeps that link visible without adding a chat message (`GH-477`).
- Users can therefore tell before sending that a card targets a waiting
  run/preflight agent and where its result appears.

## Discrepancy note

AP05.md's `TICKETS.md`/`FEEDBACK.md` gate and B6-statusmarken.md's marker
states are historical; the machine-readable store and its states above are
current.

## Entry points

- CLI: `vibe feedback`, `vibe priority`, `vibe package close`.
- Package helpers in `bin/vibe_packages.py`: `select`, `preflight`, `gate`,
  `status`, `mark-start`, `mark-blocked`, `mark-waiting-merge`, `sync-ticket`.
- Web: Nova work board at `#/project/<name>/work`; `/api/ticket`,
  `/api/feedback`, `/api/priority`. Completed tickets appear in a grid below
  the board/list instead of the `ready` column and stay behind the
  `Show done` toggle (GH-82). The `Show done` toggle now sits directly to the
  right of the search field; quick filters are in a row above the search
  (GH-108). Since GH-142 the kind and state chip groups in that row are
  separated by a thin vertical rule, without a new row or added height.
  Its number counts closed tickets of every type — packages, bugs,
  and feedback — while the separate `Erledigt` overview tile remains a
  package-only metric (GH-121). With the GitHub issue-sync opt-in, the
  `Sync issues` action sits in the shared project header action row, visible
  above the board, rather than in the settings section (GH-128). In a
  GitHub-linked project each card's ticket number is followed by a small issue
  link (GH-275). Board and
  mobile priority strip share one order state and adopt the fresh
  `/api/priority` response in place after reordering or status changes;
  running tickets show a locked badge, while drafts can be dragged and
  reordered but have no rank badge or priority controls, and the mobile
  priority strip still hides them. Reordering Ready rows in the strip merges
  the visible order into the full shared order, so saved draft positions and
  running anchors survive (GH-133, GH-160).
- Cards and the detail panel show a ticket's dependencies with their title and
  status (`erledigt`/`offen`), or an empty indicator when there are none
  (GH-405). A `blocked` row additionally carries a dependency-blocked badge.
  The work-package form offers a checkbox list of existing work packages
  (without the edited ticket itself), preselects current dependencies
  (including when copying a done package), and sends the selected IDs with
  both add and update requests; bug and feedback forms hide the editor because
  `/api/feedback` does not store dependencies. Work-package rows are derived
  from the work view state and the ticket rows.

## Records

- [F1](../F1.md) — feedback capture with title and description
- [F8](../F8.md) — hide and protect completed feedback
- [F15](../F15.md) — work packages and bugs from the UI
- [F23](../F23.md) — automatic work-package IDs
- [F29](../F29.md) — save and follow prioritization
- [AP11](../AP11.md) — ordering of package processing
- [GH-48](../GH-48.md) — unified machine-readable ticket store
- [GH-82](../GH-82.md) — completed tickets below the board and runner-owned states
- [V-009](../V-009.md) — stable ticket and feedback processing
- [B1-ticketlogik](../B1-ticketlogik.md) — ticket logic cleanup
- [worknotes-nachweis-sync](../worknotes-nachweis-sync.md) — writing the
  ticket proof back without versioning it
- [GH-108](../GH-108.md) — project detail controls and In Progress return paths
- [GH-115](../GH-115.md) — status precedence in the implementation order and mobile prioritization strip
- [GH-121](../GH-121.md) — closed-ticket count in the `Show done` toggle covers all ticket types
- [GH-128](../GH-128.md) — issue sync action in the project header, above the Work board
- [GH-133](../GH-133.md) — running badge and lock, synchronized board/strip order, no draft priority
- [GH-160](../GH-160.md) — draft cards draggable and reorderable without priority labels
- [GH-405](../GH-405.md) — dependency display, blocked badge, and dependency editing in ticket forms
- [GH-421](../GH-421.md) — a failed final verification blocks the integrated
  package ticket instead of leaving it in progress
- [GH-449](../GH-449.md) — result card criteria fallback, change counts, PR states, and run hint
- [GH-461](../GH-461.md) — structured last-commit display and PO-friendly summary draft
- [GH-477](../GH-477.md) — run/preflight question origin, visible run-agent markers and run-log link
