# Agents, models, and teams

Status: current as of 2026-12-07 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

## Agent files

- Global agents live in `~/.config/opencode/agents` as Markdown files with a
  YAML frontmatter block (name, description, mode, model, permissions).
- Vibe's project settings manage the global inventory. At runtime opencode
  still honors project-local overrides, so a project file can shadow a global
  agent.
- The structured editor changes only the fields it owns; unknown frontmatter
  fields are preserved. Invalid input is rejected before writing and leaves the
  existing file unchanged.
- Every save writes a backup; `vibe agent backups`/`restore` list and restore them.
- In the dashboard's restore confirmation, all backups of the agent are listed
  newest-first in a labelled selector and the chosen backup is restored; the
  selector refreshes when the confirmation opens and is disabled when no backup
  exists (`GH-109`).
- The agents list keeps title, search and "New Agent" on one alignment line and
  places Edit/Delete at a common bottom offset on every card. Project
  assignments in the editor render one row per project with a visible project
  name and an "Assign" checkbox label (`GH-109`). Per-project model overrides
  were removed in `GH-226`; runtime models come from teams.

### Subagent permissions (GH-321)

- The agent wizard and the agent editor expose "Subagenten-Rechte" as an
  independent dimension next to the permission preset: `keine` (none),
  `alle` (all) or `ausgewählt` (selected). "Selected" shows a checkbox for
  every eligible global agent whose mode is `subagent` or `all`.
- Scope follows the API rule: subagent permissions exist only for global
  agents. For a project agent the editor shows the control disabled with the
  "nur systemweite Agenten" hint and never sends the fields.
- The wizard always sends exactly one form on create: `task_all` for "all",
  an explicit `task_allowed` list for "selected", and an empty
  `task_allowed` list for "none". The editor sends the fields only when the
  setting changed, so saving an unrelated field or raw text leaves the
  existing policy untouched.
- The permission presets and the new-agent template keep their secure
  default `subagent * deny`; an explicit selection wins over the preset, and
  applying a preset alone preserves the file's existing subagent policy
  (`B7`). The Vibe agent can never allow subagents of its own type, and
  self-spawn otherwise follows the F32 rules (`agent_validate_hierarchy`).
- API: `POST /api/agent` (save) accepts `task_all` or `task_allowed`;
  `GET /api/agents` reports `task_mode` and `allowed_agents` per global agent.

### AGENTS.md files

- The settings section always opens on the global AGENTS.md. One compact select switches to
  a project-specific AGENTS.md; selecting a project does not add rows or cards to the page.
- All editing happens in the sidebar in a single full-text field that fills the sidebar
  width and follows resize. In project mode a collapsed, read-only, formatted-Markdown
  preview of the global file is available directly below the field; it is absent in global
  mode.
- Backups and restores are scoped to the selected file. Project backups live in
  `<project>/.vibe/agents-backups` and restore requires an explicit backup name, so a
  backup from another project or from the global store cannot be applied here.
- Managed blocks no longer exist in the UI or backend. An existing legacy block is ordinary
  file content and is preserved byte-identically; nothing is generated, updated or deleted.
  The view exposes only the full text, digest, existence flag and backups (`GH-210`).

## Roles

Roles are stored under `rollen` in `<state>/profiles.json` and map an agent to
a role such as coder, reviewer, tester, or vibe. At most one agent has the
`vibe` role; assigning it elsewhere removes the old holder, and the last vibe
agent cannot be demoted. Setup ships and provisions the standard agents
`coder`, `reviewer`, and `tester` and assigns each shipped agent its own role
only when it has no role yet, so no setup-created agent is left without a role
and existing assignments (including the `vibe` holder) are never changed
(`GH-372`).

### Role assignment in the agent editor (GH-354)

- The structured editor of a global agent offers a role select with the same
  catalog as the new-agent wizard (`coder`, `reviewer`, `vibe`, `tester`,
  `analyst`, `sonstiges`, `content-creator`) plus an explicit "no role" entry.
  It starts with the role shown for the agent in the agent list.
- Saving sends `role` only when the selection changed, and an empty string
  clears the role. Saving an unrelated structured field or raw text leaves the
  existing role untouched; the local baseline is refreshed after a successful
  save.
- Project agents cannot hold roles: the editor shows the role select disabled
  with a system-wide-only hint and never sends `role`. The save endpoint
  rejects unknown roles, roles for project agents, and demoting the last
  `vibe` agent with a form error while leaving file and roles unchanged.

### Central Vibe agent and global warning (GH-323)

- The global agent holding the `vibe` role is the central Vibe agent. The
  Agents tab starts with a "Central Vibe agent" card that shows the current
  holder, selects among all global agents, and saves the reserved role through
  the existing role action. The previous holder loses the role. The card and
  the global warning update without a restart or page reload.
- `GET /api/vibe_agent` returns the uncached status (`name`, `model`,
  `configured`, `missing_model`). `POST /api/agent` with `action=role` returns
  the fresh status in `vibe_agent`. No server-side cache sits in between, so a
  role change applies to every later request immediately.
- While no agent has the `vibe` role, every dashboard view shows a warning
  banner below the header that links to `#/agents`. A defined central agent
  without a model keeps the banner hidden; the card warns about the missing
  model instead. Visible pages refresh the warning every five seconds, so a
  change is visible everywhere without a restart.

### Assistant permission scope (GH-307)

The global agent holding the `vibe` role can be restricted to the assistant
sandbox view: read/glob/grep only on the mounted Vibe-related paths, shell only
`vibe *` plus an explicit read-only allowlist, edit only the assistant work
directory and project ticket stores, and webfetch/websearch/subagent denied.
`vibe assistant permissions --apply` writes this deny-first rule block into the
agent (a backup holds the previous file); `vibe assistant permissions --reset`
restores the `voll` preset. Only the permissions block changes - description,
model, prompt and unknown fields are preserved. The OS-level bubblewrap
boundary remains the enforcement; the permission block is defense in depth.

## Teams (GH-226, revised in GH-257)

- Teams are global, named combinations of existing agents and are stored in
  `<state>/teams.json`. There is always exactly one `default` team: it exists
  even before the file is written, can be edited, and can never be deleted.
  Setup persists the `default` team and only ever appends missing members: the
  `vibe` role holder is inserted first if missing, then missing shipped agents
  whose agent file exists. Existing members, their order, and existing model
  overrides are never removed or changed (`GH-372`).
- A saved team always contains at least one agent. New teams are seeded with the
  vibe agent; that requires a vibe agent role.
- The **Agents & Teams** view is the home of both agents and teams. Agents stay
  the primary tab and keep their list, filters, wizard and editor. The Teams tab
  shows every team as a card with its members, member count, model overrides and
  active opencode agents (`GH-257`).
- Team details open in the shared context sidebar. Creating and editing use the
  two-step editor in the edit sidebar: first the team name and the mandatory,
  filterable agent selection (plus the opencode fixed agents), then an optional
  per-agent model override step. The shared model combobox is used everywhere;
  an empty override means the agent's default model.
- `general` and `explore` are opencode-only fixed agents. They are fields of a
  team, only shown when the active harness is opencode, disabled by default, and
  require a model when enabled; the default is the vibe agent model.
- A project selects one default team in its settings (`.vibe/agents.json` key
  `team`, default `default`) and may enable the `team_per_workpackage` flag
  (disabled by default). The ticket→team assignment was removed from the project
  settings; when the flag is enabled, work-package cards in draft or ready show a
  team dropdown between the title and the actions. The dropdown starts at the
  project default team and stores the selection in the local, unversioned
  `.vibe/tickets.json`; it is never synced to GitHub. Cards in progress or done,
  and bug/feedback cards, have no dropdown (`GH-257`).
- Runtime model resolution is: team on ticket > team on project > default team >
  agent default model. The runner applies the resolved models to every team
  member and to opencode `general`/`explore`, so an agent cannot choose another
  model.
- Legacy `.vibe/agents.json` keys (`aktiv`, `modelle`, `opencode`) remain readable
  and apply only while no teams file exists.

## Model catalog and the Agents & Teams model list

- `data/models.json` uses schema 2. `validate()` requires a source and date for
  every non-unknown value and marks prices older than 90 days as stale.
- The live model list comes from the active harness (`opencode models` or
  `pi --list-models`); it determines what can actually be selected.
- The list is refreshed on application startup, once per day through a
  background scheduler, and when the user presses the refresh button in the
  Nova model list (`GH-130`). Since `GH-264` this list is the **Modelle** tab
  in the Agents & Teams view (`#/models`); the former Settings section no
  longer exists.
- Before each refresh Vibe synchronizes the selected vault credential into the
  harness (`GH-357`). A connected provider's models therefore appear after a
  refresh even without a preceding agent run, which transfers the key only for
  its own duration. A sync failure is collected with the other refresh errors;
  harness models that were read successfully are still cached and displayed.
- Every refresh starts from scratch: it queries all models and providers from
  the configured harness, fetches the detailed catalogue from
  `https://models.dev/api.json` (the underlying catalogue when that is
  unavailable), matches harness IDs to catalogue entries and replaces the
  previous list. Details cover name, provider, context size, maximum output,
  image support, release and update dates, status and price, each with its
  source and date. Values no source provides stay explicitly unknown with an
  explanation (`hinweis`) instead of being invented.
- `<state>/models-cache.json` stores the refreshed view with an atomic write,
  survives restarts and serves later GET and POST replies without another live
  run. A cache older than 24 hours, or one without a usable timestamp, triggers
  a refresh. Only a failed refresh leaves the previous cache untouched.
- After a successful refresh only models currently reported by the harness are
  shown; removed models and providers disappear and new ones appear.
- Errors from all refresh steps are collected into one aggregated notification.
  Data from steps that succeeded is still persisted and displayed, and a failed
  refresh can be retried safely.
- In Agents & Teams the model table lives in its own **Modelle** tab
  (`#/models`). The list is always visible: the toolbar with title and refresh
  sits on top, followed by the last-update line, the filter bar and the
  horizontally scrollable table. The tab only appears while the `models`
  feature is enabled; without it the Agents tab remains the only fallback.
- Models assigned to agents, role defaults or team overrides are marked as
  configured and can be shown exclusively with a filter toggle. The Nova
  "Model Catalogue" section was removed (`GH-124`); the separate dashboard
  catalogue view no longer exists (`GH-210`).
- Quick filters sit directly above that table (`GH-131`). Their axes and values
  are derived from the currently available `model_details` — provider, model
  family, context, output, image input, price status and availability — and are
  restricted to the ids the list actually offers, so catalogue-only entries
  produce no options. Missing or unknown values never produce an option. Axes
  combine with AND and with the configured-models toggle; a single reset clears
  all of them. Since `GH-258` these filters belong to the table only and are no
  longer shown inside the model selection dropdown.

## Provider catalog in onboarding (GH-315)

- The first-start OpenCode step (state D) includes a searchable provider
  explorer. The backend merges the local OpenCode models.dev cache
  (`$XDG_CACHE_HOME/opencode/models.json`, then
  `$HOME/.cache/opencode/models.json`) with an embedded fallback catalog; when
  the cache is missing or unreadable, the embedded list is used silently.
- Catalog names and ids are displayed as reported and are never translated.
  `opencode` is shown as "OpenCode" and `opencode-go` as "OpenCode Go".
- Only `id`, `name` and `doc` are read from the cache. Reading the catalog
  performs no network, process, or write calls, and the catalog carries no
  secrets.
- A process-local cache keys the projected provider entries by absolute path,
  `mtime_ns` and size, so a changed cache file is re-read and a removed one
  falls back to the embedded catalog.
- `add_key` accepts any provider id from the merged catalog or an already
  connected provider; unknown ids remain rejected. The secret is written only
  to the encrypted vault.
- OAuth sign-in continues through `opencode auth login`.

## Model selection (GH-258)

- Every model field in the dashboard uses the shared model picker
  `NV.modelCombobox`: the agent wizard, the agent editor and the team step for
  per-agent, `general` and `explore` model overrides. There are no separate
  native model selects.
- The picker is a styled dropdown sized to the viewport, so long model ids stay
  readable; the options wrap instead of being cut off and never force horizontal
  page scrolling.
- The visible field is a full-text search. Typing filters the options by a
  case-insensitive substring of the model id; the empty/default option stays
  first, and `onchange`/`data-nv-value` carry the selected id.
- Two options help find models quickly: a "Recently used" section with up to
  three last selected ids (persisted in browser `localStorage` under
  `nv-model-recent`, newest first, deduplicated, only ids the harness currently
  offers, hidden while searching) and a provider filter to the left of the list.
  The provider filter derives its values from the id prefix before the first
  `/`, appears only when at least two providers are offered, combines with the
  search, and offers an explicit "All" entry.
- The content still comes from the active harness; the picker only groups and
  filters the raw ids and does not assume a normalized catalogue structure.

## Profiles removed (GH-257)

The Settings **Profiles** component was removed together with the Teams
component; teams now own runtime model selection. On the first start after this
update a one-time migration clears the saved model profiles in
`<state>/profiles.json` (`profile` becomes empty, `aktiv` returns to `default`)
and deletes `<state>/profile-backups`. The agent→role mapping under `rollen` is
preserved because it identifies the Vibe agent and role assignments. The legacy
`vibe profile` CLI and `/api/profiles` endpoint remain for compatibility, but the
dashboard no longer exposes them.

## Harness

- The active harness is stored in `<state>/harness.json`; `VIBE_HARNESS`
  overrides it for one process.
- Supported harnesses are `opencode` and `pi`; opencode is the default when no
  selection exists.
- The dashboard's `Auswertungen → Environment` section lists every harness with
  its install state. A harness that is not installed and is not marked
  `alternative: false` reads `Nicht installiert · optionale Alternative zu
  OpenCode` (`Not installed · optional alternative to OpenCode`) instead of the
  bare `Nicht installiert`, so the optional alternative is explained rather
  than looking like a missing installation (`GH-383`).

## Platform instructions

GH-76 keeps the platform text as a hidden constant in `bin/vibe_harness.py`.
It is written as `platform_instructions.md` into the state directory and passed
to opencode through `OPENCODE_CONFIG_CONTENT`. The former `GENERAL_RULES`
block was removed from projects and templates.

## Discrepancy note

AP03.md, F17.md, and V-010.md describe agent configuration version 2 or 1; the
current `PROJECT_AGENTS_VERSION` is 3.

## Entry points

- CLI: `vibe agents`, `vibe agent new|edit|show|rm|backups|restore`,
  `vibe models`, `vibe harness status|list|use|setup`; the legacy
  `vibe profile list|use` remains but is no longer exposed in the dashboard.
- HTTP: `/api/agents`, `/api/teams`, `/api/harness`; `/api/profiles` remains a
  legacy compatibility endpoint without dashboard UI.

## Records

- [AP01](../AP01.md) — coding-agent guidelines; [AP02](../AP02.md) — mandatory test agent
- [AP03](../AP03.md) — agent management revision; [AP04](../AP04.md) — interchangeable harness
- [AP17](../AP17.md) — additional roles; [AP2-Korbat](../AP2-Korbat.md) — opencode v2 permissions
- [B2](../B2.md) — failed final verification cannot close a ticket; [B2-agentsmd-verfuegbarkeit](../B2-agentsmd-verfuegbarkeit.md) — earlier AGENTS.md availability record; [B4](../B4.md) — Pi agent directory
- [F17](../F17.md) — per-project agents; [F20](../F20.md) — Pi in the dashboard
- [F21](../F21.md) — release UI agents; [F26](../F26.md) — newer opencode versions accepted (superseded by the version-free adapter, GH-224)
- [F31](../F31.md) — edit free AGENTS.md parts; [GH-76](../GH-76.md) — hidden platform instructions
- [GH-101](../GH-101.md) — AGENTS.md settings rework, scoped backups, managed block removed
- [GH-109](../GH-109.md) — agents list/header/card layout, restore version selection, project assignment rows
- [GH-124](../GH-124.md) — expandable model list, persisted local detail lookup, configured highlight/filter, Nova catalogue section removed
- [GH-257](../GH-257.md) — Agents & Teams view, team cards/detail sidebar, per-work-package dropdown, Profiles/Settings cleanup and migration
- [GH-321](../GH-321.md) — subagent permissions configurable per global agent in the wizard and editor
- [GH-323](../GH-323.md) — central Vibe agent settable in the Agents UI, uncached status endpoint, global warning without a restart
- [GH-130](../GH-130.md) — startup/daily/manual model refresh, models.dev matching, persisted cache, aggregated errors
- [GH-357](../GH-357.md) — selected vault credential synced before refresh so connected providers' models appear
- [GH-418](../GH-418.md) — team editor save button labelled `Save team` / `Team speichern`
- [V-010](../V-010.md) — complete agent management; [V-011](../V-011.md) — evidence-based catalog
- [V-025](../V-025.md) — invalid start agent in the project selection
