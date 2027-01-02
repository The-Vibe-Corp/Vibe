# Feature documentation

Living feature documentation describes the current behavior of each feature. It is written in English and kept under [`current/`](current/). The ticket records in this directory (`<ID>.md`) are delivery records for individual work packages: most are in German and historical, and each keeps the ticket ID and title, what changed, the verification evidence, and links to the relevant living documentation. [`SPEC.md`](../../SPEC.md) remains the authority on product requirements.

## How to read this directory

| Convention | Meaning |
| --- | --- |
| `current/<name>.md` | Living documentation of the current behavior of a feature group, in English. |
| `<ID>.md` | Delivery record for one work package: ID and title, change, evidence, links. |
| Descriptive suffix, e.g. `B1-ticketlogik.md` | A reused ticket ID documented under a distinct name because the plain `<ID>.md` belongs to an older package. |
| `AP*-Korbat.md` series | A later feedback wave that reuses the AP numbers; distinguish by title and content. |
| Non-ticket slugs, e.g. `verify-tmux-isolation.md` | Records without a numeric ticket ID. |

Language note: historical records are mostly German. New and living content is written in English.

## Features

### Projects and development directories

Living documentation: [Projects and development directories](current/projects.md)

- [AP15.md](AP15.md) — fast project view via cached scrypt derivation
- [F13.md](F13.md) — project detail restructured into tabs
- [F14.md](F14.md) — project type "Rebuild"
- [F2.md](F2.md) — edit feedback and control output
- [F9.md](F9.md) — project assistant for new-project setup
- [V-008.md](V-008.md) — regression coverage for project administration and templates
- [GH-415.md](GH-415.md) — development folder rule and example in errors; a root that is itself a repository counts as a project
- [GH-537.md](GH-537.md) — setup progress, model save, and overview/home tiles update immediately and use consistent counts

### Work packages, feedback, and ticket store

Living documentation: [Work packages, feedback, and ticket store](current/work-packages.md)

- [AP11.md](AP11.md) — configurable prioritization order for work items
- [B1-ticketlogik.md](B1-ticketlogik.md) — ticket logic: one type field, calm editor
- [F1.md](F1.md) — feedback capture reduced to title and description
- [F15.md](F15.md) — create work packages and bugs in UI
- [F23.md](F23.md) — automatic work-package ID assignment
- [F29.md](F29.md) — feedback on AP11 prioritization
- [F8.md](F8.md) — hide and protect completed feedback items
- [GH-48.md](GH-48.md) — unified machine-readable ticket store
- [GH-82.md](GH-82.md) — completed tickets below the board and runner-owned states
- [GH-133.md](GH-133.md) — running badge and lock, synchronized board/strip order, no draft priority
- [GH-160.md](GH-160.md) — draft cards draggable and reorderable without priority labels
- [GH-405.md](GH-405.md) — dependency display, blocked badge, and dependency editing in ticket forms
- [GH-449.md](GH-449.md) — result card criteria fallback, change counts, PR states, and run hint
- [GH-454.md](GH-454.md) — web template README start/test guide and copyable acceptance hint in the result card
- [GH-461.md](GH-461.md) — structured last-commit display and PO-oriented summary draft without empty placeholder facts
- [GH-493.md](GH-493.md) — result card shows proven, not individually checked, and open criteria without failure symbols
- [GH-501.md](GH-501.md) — failed final verification no longer blocks merged tickets; blocked legacy packages are repaired by a normal run
- [V-009.md](V-009.md) — stabilize ticket and feedback processing
- [worknotes-nachweis-sync.md](worknotes-nachweis-sync.md) — write ticket evidence back without versioning

### Runner and package flow

Living documentation: [Runner and package flow](current/runner.md)

- [AP05.md](AP05.md) — clean package handling
- [AP10.md](AP10.md) — gate settings and deliberate continuation
- [AP4-Korbat.md](AP4-Korbat.md) — rework package completion for GitHub projects
- [B3-wartet-auf-merge.md](B3-wartet-auf-merge.md) — merged package stuck as waiting for merge
- [B5.md](B5.md) — package close workflow on merge conflict
- [B6-statusmarken.md](B6-statusmarken.md) — status markers only at status positions
- [B9.md](B9.md) — self-repair blocked packages
- [F22.md](F22.md) — preflight questions instead of abort
- [F27.md](F27.md) — resume interrupted run despite uncommitted changes
- [F4.md](F4.md) — stop after current package
- [GH-58.md](GH-58.md) — autonomous mode setting ignored
- [GH-232.md](GH-232.md) — explicit package-run state objects instead of module globals
- [GH-233.md](GH-233.md) — package prepare/finish phases split into named sections
- [GH-237.md](GH-237.md) — agent process lifecycle encapsulated in `AgentProcess`
- [GH-238.md](GH-238.md) — opencode health checks use an HTTP client instead of curl
- [GH-239.md](GH-239.md) — configuration loading, merging and validation split into testable functions
- [GH-355.md](GH-355.md) — install-relative Android acceptance hash and visible pre-loop aborts
- [GH-421.md](GH-421.md) — consistent end state after a failed final verification: check failed, work integrated (closure behavior superseded by [GH-501.md](GH-501.md))
- [GH-423.md](GH-423.md) — assistant commits new README/SPEC; plain-language dirty-tree finding and preselected agent option
- [GH-548.md](GH-548.md) — recovered blocked squash-merged packages clean up their branch as a verified merge
- [V-022.md](V-022.md) — git order as general project rule
- [V-023.md](V-023.md) — completion gate recognizes already merged packages
- [V-027.md](V-027.md) — explicit global limit behavior

### Agents, models, and profiles

Living documentation: [Agents, models, and profiles](current/agents-models.md)

- [AP01.md](AP01.md) — guidelines for coding agents
- [AP02.md](AP02.md) — mandatory test agent
- [AP03.md](AP03.md) — agent management revision
- [AP04.md](AP04.md) — interchangeable coding harness and Pi
- [AP17.md](AP17.md) — additional agent roles
- [AP2-Korbat.md](AP2-Korbat.md) — opencode v2 permission syntax and subagents
- [B2.md](B2.md) — failed final verification cannot close a ticket (closure behavior superseded by [GH-501.md](GH-501.md)); [B2-agentsmd-verfuegbarkeit.md](B2-agentsmd-verfuegbarkeit.md) — earlier AGENTS.md availability record
- [B4.md](B4.md) — Pi harness agent-directory sandbox error
- [F17.md](F17.md) — per-project agent management
- [F20.md](F20.md) — Pi integration in dashboard and app
- [F21.md](F21.md) — release UI-configured agents for a run
- [F26.md](F26.md) — OpenCode integration accepts newer versions
- [F31.md](F31.md) — view and edit AGENTS.md free sections
- [GH-76.md](GH-76.md) — hide mandatory template AGENTS.md section
- [V-010.md](V-010.md) — complete agent management
- [V-011.md](V-011.md) — clean and document model catalog
- [V-025.md](V-025.md) — invalid start agent in project selection
- [GH-258.md](GH-258.md) — reworked, searchable model selection picker
- [GH-315.md](GH-315.md) — guided provider explorer in onboarding with catalog and API-key entry
- [GH-354.md](GH-354.md) — role assignment in the global agent editor with catalog, clearing, and project-agent guard

### MCP servers

Living documentation: [MCP servers](current/mcp.md)

- [V-007.md](V-007.md) — opencode compatibility adapter
- [V-013.md](V-013.md) — lossless MCP configuration editing
- [V-014.md](V-014.md) — robust bounded MCP connection tests
- [GH-224.md](GH-224.md) — disabled MCP servers cannot be called; version-free adapter
- [GH-187.md](GH-187.md) — separate transport, handshake, and diagnostics in the MCP test code
- [GH-539.md](GH-539.md) — dashboard toggle persists the flipped state and shows the reported server state

### Agent runs and output

Living documentation: [Agent runs and output](current/runs-output.md)

- [AP14.md](AP14.md) — output view complete rework
- [AP16.md](AP16.md) — syntax highlighting in agent output
- [AP19.md](AP19.md) — session management
- [AP20.md](AP20.md) — output UI improvements
- [B11.md](B11.md) — rebuilt output view, stop ends agent
- [B12.md](B12.md) — subagents invisible in output
- [B13.md](B13.md) — send instruction error, private opencode server
- [B14.md](B14.md) — live subagent output
- [B20.md](B20.md) — scrollable preview, autoscroll, focus toggles
- [B3.md](B3.md) — send message error, automatic password file (older record; the file also holds the 2026-12-18 installer package below)
- [B6.md](B6.md) — F24 output features do not work correctly
- [F10.md](F10.md) — agent run stops automatically
- [F16.md](F16.md) — answer agent follow-up questions
- [F19.md](F19.md) — output view highlighting, control, subagents
- [F24.md](F24.md) — output view active agent and tabs
- [F25.md](F25.md) — session continuation on retry
- [F30.md](F30.md) — live, large, resizable subagent view
- [F32.md](F32.md) — subagent parallelism as opt-in
- [GH-99.md](GH-99.md) — package-owned sessions, resume and cleanup
- [V-015.md](V-015.md) — decouple agent runs and project checks
- [V-016.md](V-016.md) — test dashboard and opencode lifecycles separately
- [V-024.md](V-024.md) — detect and clean orphan run entries
- [V-026.md](V-026.md) — protect runs from foreign tmux cleanup
- [GH-88.md](GH-88.md) — output view follow mode, responsive card grid, card styling
- [GH-100.md](GH-100.md) — main-agent rows, responsive summary grid, fixed output heights
- [GH-139.md](GH-139.md) — state-dependent continue/stop buttons, equal compact size
- [GH-374.md](GH-374.md) — auth error stops after one attempt, clear error card, consistent run status
- [GH-450.md](GH-450.md) — confirm resume dialog with target package, session mode, and optional follow-up instruction
- [GH-478.md](GH-478.md) — instance/session registry, shared tmux namespace, robust guard and stop
- [GH-479.md](GH-479.md) — clear dashboard double-start conflicts, runtime owner binding, `vibe ui status`

### Verification and checks

Living documentation: [Verification and checks](current/verification.md)

- [AP5-Korbat.md](AP5-Korbat.md) — clean bugs and artifacts, improve checks
- [AP6-Korbat.md](AP6-Korbat.md) — unit test hygiene cleanup
- [AP7-Korbat.md](AP7-Korbat.md) — rework verify.sh logic
- [B15.md](B15.md) — "Go to check commands" scrolls to the verification section and opens the editor
- [B17.md](B17.md) — development and verification must not touch running instance
- [GH-46.md](GH-46.md) — fix new testing logic
- [GH-80.md](GH-80.md) — integration branch test regression failure
- [GH-397.md](GH-397.md) — VERIFY_TESTS editable and mandatory in verification settings + preflight
- [GH-416.md](GH-416.md) — clearer missing-template hint with adjacent jump button for projects without a check template
- [GH-422.md](GH-422.md) — reject TODO placeholders as check commands with a direct link to the field
- [GH-448.md](GH-448.md) — manual check result card in the Output tab (state, exit code, timestamps, log)
- [GH-491.md](GH-491.md) — automatic final check writes the shared check state and is shown as a passed or failed result in the Output tab
- [GH-510.md](GH-510.md) — stable doctor language test under parallel full load via deterministic disk usage in the fixture
- [GH-511.md](GH-511.md) — bounded retry for post-kill tmux teardown so managed stop reports absence reliably under load
- [GH-513.md](GH-513.md) — document `GET /api/verify` in the baseline inventory and drop its resolved baseline entry
- [GH-514.md](GH-514.md) — decouple starter tests from host `xdg-open` via injectable `which`
- [GH-515.md](GH-515.md) — pylint fixme in `vibe_packages.py` removed; `test_code_quality` baseline entry retired
- [GH-516.md](GH-516.md) — `ruff format` for `src/vibe` already applied by GH-512; `test_core_cleanup` and formatter check green, baseline entry already retired
- [GH-517.md](GH-517.md) — personal home paths in historical docs replaced with the `/home/nutzer` placeholder; `test_release` and `test_repository_hygiene` green, baseline entries retired
- [GH-518.md](GH-518.md) — `ToastLanguageTest` uses the complete path helper and a real `proj` directory; `test_ui_language_consistency` green (57 tests), baseline entry retired
- [GH-530.md](GH-530.md) — host-neutral guides, module names, and manual acceptance; no host-specific assumptions
- [GH-549.md](GH-549.md) — new test baseline for the current environment: all stale failure entries removed, baseline contract test allows an empty failure list
- [GH-573.md](GH-573.md) — shared test-support helpers (`cleanup_temporary`, `requires_linux_namespaces`, `VIBE_TEST_TIMEOUT`) and a smaller chat test module
- [V-001.md](V-001.md) — capture and secure unchanged inventory
- [V-002.md](V-002.md) — secure development and test environment
- [verify-tmux-isolation.md](verify-tmux-isolation.md) — verification leaves caller's tmux server untouched

### Security, permissions, and sandbox

Living documentation: [Security, permissions, and sandbox](current/security-sandbox.md)

- [AP1.md](AP1.md) — opencode-go sandbox and private server rights
- [AP13.md](AP13.md) — reach vibe locally over network
- [AP18.md](AP18.md) — set WebUI password via CLI
- [AP23.md](AP23.md) — key management
- [B7-subagent-permissions.md](B7-subagent-permissions.md) — subagent rights in template rendering
- [F3.md](F3.md) — dynamic write permissions per project
- [F7.md](F7.md) — sandbox for shell and build tools
- [GH-191.md](GH-191.md) — separate argument construction, path validation, and tool permissions in `bwrap_argv`
- [GH-216.md](GH-216.md) — existing sandbox DB no longer inherits unsupported migrations
- [GH-307.md](GH-307.md) — assistant sandbox with minimal Vibe-related access, path policy and audit log
- [GH-371.md](GH-371.md) — sandbox status derives from `bwrap` availability, never "active" without it
- [GH-411.md](GH-411.md) — honest sandbox availability: bubblewrap only, sudo/no-admin paths, no Podman backend
- [GH-471.md](GH-471.md) — standard proxy variables passed safely into the assistant sandbox; proxy values and URL credentials redacted in the audit log
- [GH-494.md](GH-494.md) — unavailable sandbox shown permanently in header, Finish, and setup with prerequisites, practical limits, and no user-local/container fallback
- [V-003.md](V-003.md) — secure process calls and inputs
- [V-004.md](V-004.md) — secure web API, add health endpoint
- [V-005.md](V-005.md) — atomic file access and safe backups
- [GH-192.md](GH-192.md) — storage failure paths cleaned up in `finally`, no broad handlers
- [fix-opencode-password-env.md](fix-opencode-password-env.md) — inherited password blocked private server

### Installation, update, and release

Living documentation: [Installation, update, and release](current/install-release.md)

- [B3.md](B3.md) — (2026-12-18, GH-366) user-local OpenCode install, no hard abort
- [B4-install-leerer-laufzustand.md](B4-install-leerer-laufzustand.md) — install fails on empty run state
- [B5-systemcheck-paketbefehle.md](B5-systemcheck-paketbefehle.md) — system-check package commands come from a per-check mapping
- [F6.md](F6.md) — universal setup process
- [GH-334.md](GH-334.md) — opencode and npm tools install without sudo
- [GH-447.md](GH-447.md) — installer PATH check and copy-pasteable next steps
- [GH-499.md](GH-499.md) — German UI labels, guarded `~/.bashrc` shell boundary, and OpenCode install docs aligned with actual behavior
- [GH-413.md](GH-413.md) — clone names dev branch, headless/remote VM access, token and password recovery
- [REPO-CLEANUP-GITHUB.md](REPO-CLEANUP-GITHUB.md) — clean repository for GitHub publication
- [V-006.md](V-006.md) — separate source, install, runtime paths
- [V-017.md](V-017.md) — production-ready starter and desktop entry
- [V-018.md](V-018.md) — install, update, rollback
- [V-020.md](V-020.md) — browser acceptance, documentation, release base
- [V-021.md](V-021.md) — install completeness and cleanup rules

### GitHub integration

Living documentation: [GitHub integration](current/github.md)

- [AP12.md](AP12.md) — prepare repository for public push
- [AP3-Korbat.md](AP3-Korbat.md) — GitHub issue support for managed projects
- [AP6.md](AP6.md) — prepare for GitHub repository
- [AP8.md](AP8.md) — checkout project from GitHub
- [AP9.md](AP9.md) — per-project token, branch control, merge request
- [B16.md](B16.md) — prepare finished packages as GitHub PRs
- [B7.md](B7.md) — GitHub authentication through UI
- [B8.md](B8.md) — project open blocked by unreachable remote
- [GH-47.md](GH-47.md) — unified bidirectional GitHub issue sync
- [GH-128.md](GH-128.md) — issue sync action in the project header above the Work board
- [GH-186.md](GH-186.md) — narrow the eight broad exception handlers in the GitHub module
- [GH-480.md](GH-480.md) — optional token for private GitHub checkouts during initial project setup
- [GH-544.md](GH-544.md) — reopened GitHub issues reopen the linked done ticket; explicit `Ticket wieder öffnen` action in the detail panel
- [GH-559.md](GH-559.md) — Codeberg and self-hosted Forgejo in the existing GitHub integration without extra configuration fields

### Costs, environment, and diagnostics

Living documentation: [Costs, environment, and diagnostics](current/costs-diagnostics.md)

- [B1.md](B1.md) — cost table refreshes after each package
- [F12.md](F12.md) — cost calculation per package and project
- [GH-87.md](GH-87.md) — remove the legacy router reconnect integration
- [GH-99.md](GH-99.md) — persisted per-package costs independent of sessions
- [GH-456.md](GH-456.md) — system check separates admin system packages from user-local tools, one OpenCode install command, and a precise cryptography/GitHub-token hint independent of the vault key
- [GH-311.md](GH-311.md) — doctor checks only general Vibe requirements, one Vibe-agent check, English CLI, and UI-language-localized entries

### Dashboard UI shell

Living documentation: [Dashboard UI shell](current/ui-shell.md)

- [AP7.md](AP7.md) — settings UI rebuilt
- [AP21.md](AP21.md) — global language and i18n switcher
- [AP22.md](AP22.md) — new vibe web UI
- [B18.md](B18.md) — harness selectable only when installed
- [B4-install-erfolg-trotz-fehler.md](B4-install-erfolg-trotz-fehler.md) — install step reports failure by exit code and offers the user-local variant
- [F11.md](F11.md) — fewer modal browser dialogs
- [F33.md](F33.md) — work-package UI Nova rework
- [F34.md](F34.md) — UI improvements, contract and plan
- [GH-56.md](GH-56.md) — project work view board and editor
- [GH-56-design-notes.md](GH-56-design-notes.md) — design contracts for work view
- [GH-57.md](GH-57.md) — settings UI rework
- [GH-67.md](GH-67.md) — shared sidebar and work cleanup
- [GH-99.md](GH-99.md) — package-grouped session display; "Run behaviour" removed
- [GH-142.md](GH-142.md) — aligned Home search, grouped project hero actions, separated quick filters
- [GH-340.md](GH-340.md) — finish-step demo button starts the guided tour; onboarding footer controls removed
- [GH-341.md](GH-341.md) — Finish step with optional project/work-package/agents/team tutorials
- [GH-342.md](GH-342.md) — Vibe assistant launcher appears without page reload when the central agent role changes
- [GH-372.md](GH-372.md) — setup provisions standard roles and a default team; preflight question links to Agents & Teams
- [GH-378.md](GH-378.md) — folder choice for the first project in the finish step
- [GH-383.md](GH-383.md) — clearer labels: Home hit count only while searching, explained Pi status, optional checks not shown as FAIL, Vibe agent step without form once done
- [GH-408.md](GH-408.md) — OpenCode decision aid, visible wait confirmation, missing-step jump list, missing Vibe agent dialog
- [GH-410.md](GH-410.md) — demo tour ends on the last stop with a labelled finish button
- [GH-412.md](GH-412.md) — installer language reaches the dashboard and messages, toasts and stored notifications follow the UI language
- [GH-414.md](GH-414.md) — OpenCode install progress hint, untested version explanation, and tested-version install action
- [GH-417.md](GH-417.md) — optional project-guide steps marked and counted; agent draft model note
- [GH-418.md](GH-418.md) — header labels, distinct settings names, context-specific save labels, modal background inertness, gates help
- [GH-420.md](GH-420.md) — provider and model reachability checks: connected and usable no longer imply a working model
- [GH-453.md](GH-453.md) — preselect development folder and warn when the Vibe workspace is selected
- [GH-455.md](GH-455.md) — open project guide survives reload until saved or skipped
- [GH-457.md](GH-457.md) — OpenCode install unpinned to latest; no tested-version notice or action
- [GH-459.md](GH-459.md) — browser locale as initial UI language; English-mode diagnostic/git/demo cleanup; localized SPEC.md headings
- [GH-460.md](GH-460.md) — separate transient confirmation toasts from persistent bell notifications; prioritize important notices and completed verifications
- [GH-462.md](GH-462.md) — finish missing-step separator, distinct save label for the test-suite editor, and chat reload recovery during a running answer
- [GH-472.md](GH-472.md) — persisted chat job state and localized terminal status survive reload and dashboard restart
- [GH-473.md](GH-473.md) — configurable chat timeout, localized job progress with live elapsed time, and explicit UI cancel button
- [GH-474.md](GH-474.md) — reliable stop of the whole sandbox process tree and protection against old jobs
- [GH-475.md](GH-475.md) — chat keeps polling after terminal jobs, shows background status and late replies with a clickable refresh hint
- [GH-476.md](GH-476.md) — chat job lifecycle audit entries for start, sandbox activation/denial and terminal end states with redacted reasons and durations
- [GH-477.md](GH-477.md) — question cards targeting a waiting run/preflight agent are marked with badge, target note and run-log link; post-answer status notice without a chat reply
- [GH-490.md](GH-490.md) — keyless OpenCode free models as usable provider access, visible free-model choice, and truthful decision aid
- [GH-492.md](GH-492.md) — OpenCode setup step done only with connected access; Finish lists both missing provider and Vibe agent
- [GH-496.md](GH-496.md) — serialized save/select and key check, quiet running state without contradictory warnings, clear failure alert, and retry on rejected/check errors
- [GH-541.md](GH-541.md) — assistant launcher no longer covers the ticket detail delete button
- [GH-547.md](GH-547.md) — Home view renders project content without waiting for setup probes; guide card and fresh-install redirect follow asynchronously
- [GH-566.md](GH-566.md) — chat jobs no longer die with exit `-9` when the starting HTTP request thread ends
- [GH-568.md](GH-568.md) — ADR for the chat job lifecycle: state machine, transitions, job-file schema and operating assumptions
- [GH-569.md](GH-569.md) — kernel-based chat job stop via the bwrap leader and PID namespace instead of the `/proc` process-tree tracker
- [GH-570.md](GH-570.md) — unsandboxed chat job fallback: process-group stop, empty-group confirmation, best-effort child subreaper, documented guarantees and limits
- [GH-571.md](GH-571.md) — chat job file schema v2 with one migration, runtime flock owner lock and one-rule orphan reconciliation
- [GH-572.md](GH-572.md) — simplified stop coordination with one logical job state, one lifecycle thread and a single late-event gate
- [GH-574.md](GH-574.md) — chat UI status model bound to the six logical states, active-only polling with one completion refresh, visible `stop_failed` retry, and removal of background/late-reply UI paths

### Cross-cutting and internal work

No living documentation yet.

- [AP24.md](AP24.md) — project licence
- [F28.md](F28.md) — pylint improvement round
- [GH-60.md](GH-60.md) — code janitor round
- [GH-68.md](GH-68.md) — codebase-wide janitor analysis
- [V-019.md](V-019.md) — gradual frontend and backend modularization
- [GH-70.md](GH-70.md) — feature documentation index and living docs
- [GH-145.md](GH-145.md) — unit-test baseline cleanup and stale-contract migration
- [GH-159.md](GH-159.md) — prune dead baseline entries and de-flake a preflight timing bound
- [GH-185.md](GH-185.md) — split the `vibe_core` god module into domain modules with a thin facade
- [GH-188.md](GH-188.md) — separate loading, profile resolution, and validation in `vibe_paths.resolve()`
- [GH-512.md](GH-512.md) — resolve the `src/vibe` import cycle by extracting setup progress storage into `vibe_setup_state`

## Reused ticket IDs and naming collisions

- B1, B3, B4, B5, B6, and B7 each have an older closed package in the plain file (`B1.md`, `B3.md`, `B4.md`, `B5.md`, `B6.md`, `B7.md`) and newer packages under a descriptive suffix (`B1-ticketlogik.md`, `B3-wartet-auf-merge.md`, `B4-install-leerer-laufzustand.md`, `B4-install-erfolg-trotz-fehler.md`, `B5-systemcheck-paketbefehle.md`, `B6-statusmarken.md`, `B7-subagent-permissions.md`). `B4.md` has two such follow-ups; the third B4 links from an appended section in the plain file.
- `B1.md` contains three same-ID entries: the original cost-table record (2026-11-07) plus two appended sections — project models (2026-11-20) and ticket logic (2026-11-24, which links to `B1-ticketlogik.md`).
- `B3.md` follows that pattern: the older password-file record (2026-11-08) plus an appended section for the 2026-12-18 installer package (GH-366), linked from the installation list above.
- `AP1.md` (opencode-go sandbox and private server rights) and `AP01.md` (guidelines for coding agents) are different topics sharing a number.
- `AP7.md` exists; there is no `AP07.md`.
- The `AP*-Korbat.md` series documents a later feedback wave reusing the AP numbers; distinguish entries by title and content.
- B10, B19, and V-012 have no record files in this repository.
- `GH-56.md` and `GH-56-design-notes.md` are design contracts for the work view and belong to the same package.

## Verified discrepancies between historical records and current implementation

The following points were checked against the current implementation while building this index. They are recorded as discrepancies, not as current behavior.

- [`AP05.md`](AP05.md) describes a branch pattern `vibe/<name>-<ID>-…`; the current default pattern is `feature/{owner}/{id}` (`bin/vibe_packages.py`, `DEFAULT_PACKAGE_BRANCH_PATTERN`).
- [`AP05.md`](AP05.md) describes the gate as checking TICKETS.md/FEEDBACK.md markers; the current gate reads `TICKET-<ID>.json` evidence against `.vibe/tickets.json` (`bin/vibe_packages.py`, `gate_errors`).
- [`B6-statusmarken.md`](B6-statusmarken.md) describes marker states in TICKETS.md/FEEDBACK.md; states are now fields in `.vibe/tickets.json` (`bin/vibe_tickets.py`, `STATES`).
- [`F9.md`](F9.md) lists TICKETS.md/FEEDBACK.md among the assistant's files; the current `vibe_guide.FILES` is SPEC.md, AGENTS.md, `.vibe/project.env`, and README.md (`bin/vibe_guide.py`).
- [`F13.md`](F13.md) describes four project detail tabs; the current UI has five tabs (overview, work, output, assistant/"Beschreibung", settings; `bin/web/nova-project.js`). `docs/handbuch.md` calls the assistant tab "Assistent"; the current UI label is "Beschreibung".
- [`AP03.md`](AP03.md), [`F17.md`](F17.md), and [`V-010.md`](V-010.md) describe project agent configuration version 2 or 1; the current `PROJECT_AGENTS_VERSION` is 3 (`bin/vibe`).
- Several historical records name `scripts/verify.py` as the verification entry point (for example [`V-002.md`](V-002.md), [`F31.md`](F31.md), and [`verify-tmux-isolation.md`](verify-tmux-isolation.md)); the canonical engine is `scripts/verify_engine.py`, and `verify.py` is a compatibility shim (the split is documented in [`AP7-Korbat.md`](AP7-Korbat.md)).
- [`V-001.md`](V-001.md) states 22 import-manifest entries; the current manifest covers 70 files (`docs/import-manifest.json`, which grew over later tickets).
- SPEC.md requires auditable logs for security-sensitive actions; no dedicated audit-log implementation was located in the current code (`bin/vibe-web.py`). This remains an open discrepancy and is not documented as behavior.

## Related documentation

- [`SPEC.md`](../../SPEC.md) — product scope and binding requirements.
- [`docs/handbuch.md`](../handbuch.md) — UI and CLI operation.
- [`docs/betrieb.md`](../betrieb.md) — paths, processes, diagnostics, installation, and release.
- [`docs/grenzen.md`](../grenzen.md) — known limits and unsupported functions.
- [`docs/compatibility.md`](../compatibility.md) — harness and environment compatibility.
- [`docs/checkliste.md`](../checkliste.md) — acceptance checklist with versions and results.
- [`docs/baseline.md`](../baseline.md) — verification baseline.
- [`docs/abnahme.md`](../abnahme.md) — documented host-neutral manual check.
- [`docs/verification-baselines.md`](../verification-baselines.md) — baseline exceptions and handling.
- [`docs/trilium-index.md`](../trilium-index.md) — mapping of records to Trilium notes.

This index was created by GH-70. Historical review reports live under [`docs/reviews/`](../reviews/) and are not re-indexed here.
