# Agents, models, and profiles

Status: current as of 2026-11-25 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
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
agent cannot be demoted.

## Teams (GH-226)

- Teams are global, named combinations of existing agents and are stored in
  `<state>/teams.json`. There is always exactly one `default` team: it exists
  even before the file is written, can be edited, and can never be deleted.
- A saved team always contains at least one agent. New teams are seeded with the
  vibe agent; that requires a vibe agent role.
- The team editor is two-step: first the mandatory agent selection (plus the
  opencode fixed agents), then optional per-agent model overrides. The shared
  model combobox is used everywhere; an empty override means the agent's default
  model.
- `general` and `explore` are opencode-only fixed agents. They are fields of a
  team, only shown when the active harness is opencode, disabled by default, and
  require a model when enabled; the default is the vibe agent model.
- A project selects one team in its settings (`.vibe/agents.json` key `team`,
  default `default`). The optional `team_per_workpackage` flag, disabled by
  default, allows a per-ticket team in the local `.vibe/tickets.json`; that value
  is never synced to GitHub.
- Runtime model resolution is: team on ticket > team on project > default team >
  agent default model. The runner applies the resolved models to every team
  member and to opencode `general`/`explore`, so an agent cannot choose another
  model.
- Legacy `.vibe/agents.json` keys (`aktiv`, `modelle`, `opencode`) remain readable
  and apply only while no teams file exists.

## Model catalog and the settings model list

- `data/models.json` uses schema 2. `validate()` requires a source and date for
  every non-unknown value and marks prices older than 90 days as stale.
- The live model list comes from the active harness (`opencode models` or
  `pi --list-models`); it determines what can actually be selected.
- The list is refreshed on application startup, once per day through a
  background scheduler, and when the user presses the refresh button in the
  Nova settings model list (`GH-130`).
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
- In the Nova settings the model table lives inside the `details[data-nv-models]`
  expandable, which is collapsed by default. Models assigned to agents, role
  defaults or profiles are marked as configured and can be shown exclusively
  with a filter toggle. The Nova "Model Catalogue" section was removed (`GH-124`);
  the separate dashboard catalogue view no longer exists (`GH-210`).
- Quick filters sit directly above that table (`GH-131`). Their axes and values
  are derived from the currently available `model_details` — provider, model
  family, context, output, image input, price status and availability — and are
  restricted to the ids the list or combobox actually offers, so catalogue-only
  entries produce no options. Missing or unknown values never produce an option.
  Axes combine with AND and
  with the configured-models toggle; a single reset clears all of them. The
  same shared filter state is available inside every model combobox (settings
  profiles, agent wizard, agent editor model, team model overrides): the bar is
  rendered inside the dropdown, the search query is applied before the filters,
  and a reset or change in any bar updates all the others immediately.

## Profiles

- `default`, `free`, `mid`, and `high` are protected standard profiles; user
  profiles can be added. Profiles assign models per role.
- Applying a profile resolves each role through the chain: profile value →
  default role model → model of the vibe agent.
- All resolved models are checked against the live list before the first agent file is written; an empty profile reports nothing as applied.
- The writes are sequential and have no rollback. Prevalidation prevents an
  unknown model, but a later filesystem error can leave earlier agents updated.
  This remains a gap against the spec's transactional-or-reversible rule.

## Harness

- The active harness is stored in `<state>/harness.json`; `VIBE_HARNESS`
  overrides it for one process.
- Supported harnesses are `opencode` and `pi`; opencode is the default when no
  selection exists.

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
  `vibe models`, `vibe profile list|use`, `vibe harness status|list|use|setup`.
- HTTP: `/api/agents`, `/api/profiles`, `/api/harness`.

## Records

- [AP01](../AP01.md) — coding-agent guidelines; [AP02](../AP02.md) — mandatory test agent
- [AP03](../AP03.md) — agent management revision; [AP04](../AP04.md) — interchangeable harness
- [AP17](../AP17.md) — additional roles; [AP2-Korbat](../AP2-Korbat.md) — opencode v2 permissions
- [B2](../B2.md) — AGENTS.md in the package; [B4](../B4.md) — Pi agent directory
- [F17](../F17.md) — per-project agents; [F20](../F20.md) — Pi in the dashboard
- [F21](../F21.md) — release UI agents; [F26](../F26.md) — newer opencode versions accepted (superseded by the version-free adapter, GH-224)
- [F31](../F31.md) — edit free AGENTS.md parts; [GH-76](../GH-76.md) — hidden platform instructions
- [GH-101](../GH-101.md) — AGENTS.md settings rework, scoped backups, managed block removed
- [GH-109](../GH-109.md) — agents list/header/card layout, restore version selection, project assignment rows
- [GH-124](../GH-124.md) — expandable model list, persisted local detail lookup, configured highlight/filter, Nova catalogue section removed
- [GH-130](../GH-130.md) — startup/daily/manual model refresh, models.dev matching, persisted cache, aggregated errors
- [V-010](../V-010.md) — complete agent management; [V-011](../V-011.md) — evidence-based catalog
- [V-025](../V-025.md) — invalid start agent in the project selection
