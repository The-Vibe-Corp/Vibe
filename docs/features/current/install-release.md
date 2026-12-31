# Installation, update, and release

Status: current as of 2026-12-11 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

Installation changes program files only. Runtime data, personal configuration,
backups, and projects survive updates and uninstalls; source, installation, and
runtime remain separate paths (`V-006`). Since GH-161 a fifth location holds
durable Git data such as the local bare remote; it is user-selectable exactly
like installation, runtime, and state (config key `data`, `profiles.<name>.data`,
`VIBE_DATA`, or an explicit override) and defaults to `<workspace>/_data`.

## Setup

- `install-vibe.sh` is the Linux entry point and delegates to
  `scripts/setup-vibe.py --yes --update --source "$KIT"`; it passes
  `--vibe "$VIBE"` only when `VIBE` is set and forwards additional arguments
  unchanged. `setup-vibe.cmd` is the Windows entry point.
- Workspace, installation directory, log/runtime directory, and data directory
  are separate. The setup accepts `--vibe`, `--install`, `--logs`, and `--data`;
  interactively it asks for each path with its default, while `--yes` uses the
  defaults without asking. Without `--vibe`, `VIBE`, or a configured workspace,
  the documented default is `~/vibe-workspace`; the setup prints it explicitly
  and an existing `VIBE` value or configuration always wins (GH-296). A
  non-default data path is persisted as `profiles.prod.data`; the default
  `<workspace>/_data` stays implicit (GH-174).
- Output is available in German and English: `--lang de|en` overrides the
  system language (`LANG`/`LC_ALL`, or the Windows UI language), and English is
  the fallback. Commands and paths keep their original spelling (GH-296).
- The setup detects Linux distribution, container, or Windows, checks Python
  3.8+ early and the required tools, offers installation through the present
  package manager, prints copyable per-OS install commands for missing tools,
  and writes the program files. It does not run project commands, model calls,
  or router actions. npm-based tools (opencode and pi) are installed as the
  normal user and never receive the privilege prefix; system packages keep
  using root/sudo through the detected package manager. Without root/sudo,
  npm commands remain available while system-package commands are not offered
  (GH-334). When the global npm prefix is not writable, the setup offers a
  user-local install (`--prefix <home>/.local`) with explicit consent; `--yes`
  and `--install-deps` count as consent, and declining runs only the system
  package commands (GH-366). If after file installation the only missing
  required tools are harness tools (`opencode`/`pi`), the setup prints a warning
  instead of aborting, exits 0, and starts the dashboard because the setup
  assistant can install OpenCode later. Tool detection and `vibe doctor` also
  look in `<home>/.local/bin`.
- After a successful install (not for `--preview`, `--rollback`, or
  `--uninstall`) the setup prints a completion message, starts the dashboard
  through the launcher, waits for `/api/health`, and opens the browser at
  `#/setup`. If that fails it prints the address for manual opening. `--no-start`
  skips the automatic start (GH-296).
- At the end of a POSIX install the setup checks whether the launcher directory
  (`<home>/.local/bin`) is in the caller's `PATH`, comparing normalized entries
  against the original `PATH` captured before the user-local npm prefix can
  mutate `environ`. If present, the next steps keep the bare commands
  `vibe list | vibe doctor | vibe ui`. If missing, the next steps use the
  shell-quoted full launcher path (`shlex.quote`, so paths with spaces stay
  copy-pasteable) and a hint prints an immediate
  `export PATH=<launcher-dir>:"$PATH"` line plus permanent setup in `~/.profile`
  or `~/.bashrc`, noting that the same applies to commands from
  `pip install --user` or npm `--prefix ~/.local`. Shell profiles are not
  modified. Windows output and `--no-launcher` keep the bare commands (GH-447).
- The installed program set must cover every sibling module imported by either
  entry point, `bin/vibe` and `bin/vibe-web.py`. `PROGRAM_FILES` is checked
  against both AST-derived import lists and against all regular files shipped
  in `bin/`; an installed-dashboard test starts the copied `vibe-web.py` and
  waits for `/api/health` (GH-122). This prevents a new module from being
  imported by the dashboard but omitted from an update.
- Modes include install/reuse, `--update`, `--rollback`, and `--uninstall`;
  `--preview` (alias `--dry-run`) prints the plan without writing, and
  `--version` prints the source version.
- An update makes a backup (`backup-<timestamp>/` with `backup.json`).
  `--rollback` restores a chosen or the newest backup. Uninstall removes the
  installed program files; projects and runtime data remain.

## Protection of the running instance

- `--update` on the active installation is refused unless an authorized
  `--source` is supplied. Updates, rollbacks, and uninstalls are also refused
  while an agent run, dashboard, or opencode session is active; `--force`
  overrides this deliberately.
- Dashboard, opencode server, and agent runs use one reachable tmux namespace
  per runtime: an explicit non-empty `TMUX_TMPDIR` when provided, otherwise
  `<runtime>/tmux` (created with private permissions for new sessions).
  Managed tmux invocations remove inherited `TMUX`/`TMUX_PANE` so that an
  unrelated caller session cannot redirect them. This keeps identical session
  names in separate runtimes/namespaces from colliding (GH-478).
- `<runtime>/instances.json` (`{"version": 1, "instances": [...]}`) records
  managed dashboard and opencode-server instances with lock-protected atomic
  writes. Entries carry id, kind (`ui`/`server`), profile, session,
  `tmux_server`, recorded `tmux_tmpdir`, best-effort socket path, PID, UI
  port/bind or opencode port, start time, runtime, installation, and
  workspace. The dashboard instance id is passed as `VIBE_WEB_INSTANCE` and
  also written to `web.instance`, matching `/api/health`. Starting a service
  refuses a duplicate live or uncheckable instance for the current
  runtime/profile (naming the recorded port) and ignores/prunes confirmed
  stale entries.
- `vibe ui start` refuses a second managed dashboard for the same
  runtime/profile even when a different port is requested. The conflict
  message names the existing instance URL and `vibe ui stop`; start checks,
  session spawn, and registration are serialized per runtime so concurrent
  starts cannot race past the check. An unregistered live dashboard process
  is likewise detected through `<runtime>/web.owner` and reported instead of
  starting a second instance (GH-479).
- `<runtime>/web.owner` binds the runtime to the live dashboard process
  (PID, instance id, bind, port) and is written atomically under a runtime
  lock together with `web.instance` and `web.token`. A live foreign owner
  blocks `prepare_runtime` before any token or instance file is modified, so
  a running dashboard keeps consistent `web.instance`/`web.token` values and
  its health response remains attributable to the recorded instance.
  Confirmed dead or gracefully released owners (crash or `vibe ui stop`) are
  taken over by the next start; same-process restart preparation stays
  allowed (GH-479).
- `dashboard_health` accepts an optional explicit expected instance id; the
  default still compares against `web.instance`. `vibe ui status` reports the
  active managed dashboard instance(s) of the current runtime/profile with
  their recorded URL/port and instance id without creating runtime or tmux
  files, and reports when no dashboard is running. Separate profile/runtime
  paths (prod/dev) remain independent (GH-479).
- `vibe ui stop` and `vibe server stop` inspect all registry entries of the
  matching runtime/profile/kind, each in its recorded namespace and server,
  plus the canonical legacy session in the effective namespace. They kill only
  Vibe-managed sessions of that kind (legacy sessions with only
  `VIBE_MANAGED` remain accepted; conflicting `VIBE_RUNTIME`/`VIBE_PROFILE`
  markers are not adopted), verify the session is gone, prune stopped or
  confirmed-absent entries, keep entries whose namespace is unreachable or
  whose kill could not be verified, and report those failures with a non-zero
  exit code.
- The update/rollback/uninstall guard reads both `runs.json` and
  `instances.json` (missing, empty, or whitespace-only files do not block;
  non-empty unreadable or invalid content blocks as unreadable). A tmux probe
  distinguishes a reachable absence from connection failures: live registry
  entries or live run records whose session cannot be probed block as "not
  checkable" instead of being called orphaned, and a live PID with an absent
  session blocks conservatively. Confirmed absent sessions with a dead or
  missing PID are treated as stale. Fixed service names are checked in the
  shared runtime namespace and legacy context; a session whose explicit
  `VIBE_RUNTIME` marker names another runtime is ignored, while a missing
  marker keeps blocking as before. New sessions carry `VIBE_MANAGED`,
  `VIBE_RUNTIME`, and `VIBE_PROFILE` markers.
- The installed `version.json` records version, commit, and source of the
  release; `VERSION` is used when the repository is the source. The dashboard
  exposes the same release identity through `/api/health` and `vibe doctor`.

## Integrity and release evidence

- `docs/import-manifest.json` lists SHA-256 hashes for the imported program
  files and metadata. `scripts/check-import-manifest.py` verifies them as part
  of `quick`; the current manifest covers 137 files.
- `docs/baseline-installation.sha256` is the snapshot of the active
  installation produced with `scripts/active-install.py snapshot`. Its `verify`
  mode checks that the installation still matches; runtime data and caches are
  outside the scope.
- `scripts/build-release.py` builds a release from versioned files without
  personal data.
- The setup ships `<install>/verify/verify-marker.txt` and
  `<install>/verify/verify.sha256` from `data/verify/`; the runner uses them
  for the `TYPE=android` acceptance check relative to the installation, with
  `VERIFY_HASH_FILE` as an explicit override (GH-355).

## Version bump

A version bump is a manual change:

- Set `VERSION` to the new three-part `x.y.z` value.
- Refresh the `VERSION` entry in `docs/import-manifest.json`: update `bytes`
  and `sha256`, and add an `aenderungen` record for the change.
- No test changes are required; `bash scripts/verify.sh quick` and
  `bash scripts/verify.sh full` stay green.

## Starter and desktop entry

- `scripts/vibe_starter.py start|stop|status` enters the explicitly configured
  container (`container` config key or `VIBE_CONTAINER`) when not already
  inside, starts the dashboard, waits for `/api/health`, and opens the browser.
  Without container configuration it runs directly in the current environment.
  A file lock prevents duplicate dashboards, and a foreign service on the port
  is not adopted as Vibe.
- `scripts/vibe-desktop.py install|uninstall|status` installs or removes the
  per-user menu entry, starter, and icon. Uninstall removes only files whose
  checksum still matches its install manifest.

## Discrepancy note

`V-001.md` says the import manifest had 22 entries; the current manifest has
124 because later tickets added files.

## Entry points

- CLI: `./install-vibe.sh`, `setup-vibe.cmd`,
  `python3 scripts/setup-vibe.py`, `python3 scripts/vibe_starter.py`,
  `python3 scripts/vibe-desktop.py`, `python3 scripts/active-install.py`.
- Files: `VERSION`, `<install>/version.json`, `<install>/backup-*/backup.json`,
  `docs/import-manifest.json`, `docs/baseline-installation.sha256`.

## Records

- [B4-install-leerer-laufzustand](../B4-install-leerer-laufzustand.md) — install with empty run state
- [F6](../F6.md) — universal setup process
- [REPO-CLEANUP-GITHUB](../REPO-CLEANUP-GITHUB.md) — repository cleanup for publication
- [V-006](../V-006.md) — separate source, installation, and runtime paths
- [V-017](../V-017.md) — production-ready starter and desktop entry
- [V-018](../V-018.md) — install, update, and rollback
- [V-020](../V-020.md) — browser acceptance, documentation, release base
- [V-021](../V-021.md) — install completeness and cleanup rules
- [GH-122](../GH-122.md) — dashboard module missing after update
- [GH-296](../GH-296.md) — installation path and documentation (ON-8)
- [B3 (GH-366)](../B3.md) — user-local OpenCode install and harness-only warning
- [GH-447](../GH-447.md) — launcher PATH check and copy-pasteable next steps
- [GH-413](../GH-413.md) — clone names `dev`, headless/remote-VM access, token/password recovery
- [GH-478](../GH-478.md) — instance/session registry, shared tmux namespace, robust guard and stop
