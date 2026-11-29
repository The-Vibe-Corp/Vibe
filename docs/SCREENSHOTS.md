# Screenshots

This gallery shows the Vibe Nova dashboard in everyday use. Every image is a real
capture of the running application with fictional demo data: sample projects,
work packages, agents, models, and runs that do not belong to any real person or
project. Both the light and the dark theme are included, and each image can be
opened in full size to read the details. The interface is shown in German, one of
Vibe's supported languages, so buttons and column labels appear in German.

## Dashboard and projects

The Home view gives an overview of all projects with their name, type, run state,
and the number of open work items.

<img src="screenshots/dashboard-light.png" alt="Vibe Home view in light theme with pinned and unpinned demo projects, run state and open work item counts" width="900">

*The Home view in the light theme: pinned and unpinned demo projects with name, type, run state, and open work items, plus project search and quick actions.*

<img src="screenshots/dashboard-dark.png" alt="Vibe Home view in dark theme with pinned and unpinned demo projects, run state and open work item counts" width="900">

*The same Home view in the dark theme, with the pinned and unpinned projects, search, quick actions, and the open-questions banner.*

<img src="screenshots/project-work-dark.png" alt="Project detail Work tab in dark theme with the ticket board and its draft, ready and in-progress columns" width="900">

*Project detail, Work tab, dark theme: the ticket board inside the project view with the Entwurf, Bereit zur Implementierung, and In Umsetzung columns.*

## Work packages and agent runs

Work packages are tracked from draft to completion, and a run can be followed
live in the output view, including the subagents it starts.

| Work packages | Run output |
|---|---|
| <img src="screenshots/work-packages-light.png" alt="Ticket board in light theme with the Entwurf, Bereit zur Implementierung and In Umsetzung columns, demo card IDs and type badges" width="420"> | <img src="screenshots/output-dark.png" alt="Run output view in dark theme showing the log of a work package and its subagents" width="420"> |
| The ticket board in the light theme: demo tickets with IDs such as CHK-9 and B-2, type badges (Paket, Bug, Feedback), and status badges across the three columns. | Live run output in the dark theme: the log of a demo work package together with the subagents it launched. |

## Agents, models and MCP

Agents, models, and MCP servers are configured in one place and assigned to
roles such as coder and reviewer.

| Agents | Models |
|---|---|
| <img src="screenshots/agents-light.png" alt="Agents view in light theme with agent cards showing scope, role badge, model and edit actions" width="420"> | <img src="screenshots/models-dark.png" alt="Model list in dark theme with model ID, provider, price, source and availability status" width="420"> |
| The agents view in the light theme: demo global and project agents with their scope, role badge, model, and edit/delete actions. | The model list in the dark theme: model ID, provider, price, source, and availability status such as verfügbar. |

<img src="screenshots/mcp-light.png" alt="MCP server settings in light theme with the filesystem and docs-search demo servers, scope, active state and command or URL" width="700">

*MCP servers in the settings, light theme: the filesystem and docs-search demo servers with scope, active state, command or URL, and action buttons.*

## Activity, costs and settings

Activity and cost views make runs and spending traceable without leaving the
dashboard.

| Activity | Costs |
|---|---|
| <img src="screenshots/activity-dark.png" alt="Activity view in dark theme with run and question counters and open question cards with answer options" width="420"> | <img src="screenshots/costs-light.png" alt="Cost overview in light theme with total cost, token and session counters and a per-project cost table" width="420"> |
| The activity view in the dark theme: counters for Läufe, Offene Fragen, and Blockiert, plus open question cards with answer options. | The cost overview in the light theme: total cost, input, cache, and output tokens, sessions, and a cost table with one row per project. |

## Related documentation

- [Dashboard UI shell](features/current/ui-shell.md) — navigation, work view, and visual style
- [Work packages](features/current/work-packages.md) — ticket semantics and lifecycle
- [Agents, models, and profiles](features/current/agents-models.md) — configuration and role assignment
