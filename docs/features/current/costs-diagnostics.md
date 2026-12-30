# Costs, environment, and diagnostics

Status: current as of 2026-11-26 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

Vibe reports token usage and cost persisted on work packages. It also exposes
resolved paths and environment checks.

## Costs

- `vibe costs [project]` shows sessions, input tokens, cached input, output
  tokens, and cost per package and as a total. Without a project it shows one
  row per project. The view is read-only and makes no model calls (`F12`).
- The source of the overview is the persisted `costs` record on each work
  package in `<project>/.vibe/tickets.json`; it no longer depends on live
  harness sessions. Usage of every session that ran for a package is summed
  into that package, and the per-session entries are overwritten, not added,
  when a package is processed again (GH-99).
- On successful package completion, usage is read from the opencode database
  (opened read-only, primary plus mounted/sandbox databases) and flushed to the
  package before its session assignments are removed. Pause, abort and failed
  runs do not flush or clean up. Migration adopts only unambiguous legacy
  assignments; unmapped legacy sessions are reported by `vibe sessions migrate`
  and are not guessed into a package (GH-99).
- Prices are per 1 million tokens in EUR in the CLI. Precedence is project user
  prices, global user prices, system prices, then the catalog's free/unknown
  classification. Unknown prices are shown explicitly and counted as 0.
- Project user prices live in `<install>/costs.json`, global user prices in
  `<state>/global-prices.json`, and system prices in `<install>/prices.json`.
  The dashboard under `Auswertungen → Kosten` edits prices and can display USD
  using the configured rate; the CLI reports EUR.
- The Nova cost overview (`Auswertungen → Kosten`) shows one compact,
  single-line row per project; long names are truncated with a full-name
  tooltip and narrow viewports scroll horizontally (GH-114).
- An expanded project shows a monthly summary card with labelled fields for
  sessions, input, cached input, output and cost. Token counts and monetary
  values follow the active UI locale (`de-DE` or `en-US`); costs keep four
  decimals and the configured currency symbol (GH-114).
- Since GH-275 the month rows are collapsible: the package/session rows are
  grouped below their month and stay hidden until the month is expanded. The
  month row itself keeps its five summary fields unchanged. Packages without
  a month appear in a final "Without month" group. All month groups start
  collapsed.
- The project price editor lists every model used in the project, including
  subagent models from `/api/project-agents` (`general`, `explore`). One row
  per model shows agent-role badges and existing prices. Price fields are
  locale-formatted currency inputs; German and English formats, currency
  symbols/codes and non-breaking spaces are accepted, negative/invalid/empty
  input is rejected without saving, and USD entries are converted back to the
  stored EUR base price (GH-114).
- Runtime behavior against unusual or unreadable session schemas was not
  verified here beyond the fallbacks in the code path.

## Paths and environment

- `vibe paths [prod|dev] [--json]` prints the active profile, source,
  workspace, installation, runtime, state, configuration, agent directory,
  container, and the dashboard/opencode URLs. It resolves but changes nothing.
- `vibe doctor` reports only general Vibe requirements: workspace writability,
  required tools (`git`, `tmux`, `python3`, `curl`, `flock`), the dashboard
  port, harness selection, the selected harness with a diagnostic version row,
  the `cryptography` Python package for encrypting new GitHub tokens, a single
  `vibe_agent` check for the global agent in role `vibe`, the model catalog,
  and free disk space. Project- or environment-specific checks (Android, KVM,
  container, Java) and per-agent or per-project sandbox rows are not part of
  the doctor (`GH-311`, `GH-312`). Missing `cryptography` does not block
  creating the vault key: the OpenCode key vault uses its own AES-GCM, and the
  doctor hint states that the vault key continues to work independently
  (`GH-456`).
- Doctor CLI output is English by default: the heading, status words
  (`OK`/`FAIL`/`HINT`), and usage line stay English, while
  `vibe doctor --lang de` localizes only the entry labels and hints.
  `doctor_entries(lang)` provides that localized entry text, `doctor_fresh`
  passes `--lang` to the fresh `vibe doctor --json` child, and
  `GET /api/doctor` forwards the active UI language so the dashboard shows the
  same checks in German or English (`GH-311`).
- The dashboard's `Auswertungen → Environment` section renders the same checks
  with their group: a failed check of the `optional` group (for example free
  disk space) shows the `HINW`/`HINT` pill instead of `FEHL`/`FAIL` and
  carries an explicit muted `Optional` marker, while a failed required check
  keeps `FEHL`/`FAIL` (`GH-375`, `GH-383`).
- Missing OpenCode produces one install remediation matching the npm write
  permissions (`npm install -g @opencode/cli`, or `--prefix ~/.local` when the
  global prefix is not writable) instead of duplicate harness/version rows with
  an unusable global command (`GH-456`). The packages transition card carries
  a stable `category` (`system`/`user`) per command and groups user-local
  `pip`/`npm --prefix` commands separately from system packages with
  administrator rights (`GH-456`).

## Entry points

- CLI: `vibe costs`, `vibe paths`, `vibe doctor`.
- HTTP: `/api/costs` for the cost view and price edits.
- Files: `<project>/.vibe/tickets.json` (persisted package costs),
  `<install>/costs.json`, `<install>/prices.json`,
  `<state>/global-prices.json`.

## Records

- [B1](../B1.md) — cost table refreshes after each package
- [F12](../F12.md) — cost calculation per package and project
- [GH-99](../GH-99.md) — persisted per-package costs and session ownership
- [GH-114](../GH-114.md) — compact overview, monthly summary, all-model price entry
