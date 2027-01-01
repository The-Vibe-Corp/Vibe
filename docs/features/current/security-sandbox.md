# Security, permissions, and sandbox

Status: current as of 2026-12-01 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

Vibe is a local application: access control protects the dashboard, write
permissions and gates bound agent work, and a sandbox can limit writes.

## Network binding and login

- The dashboard binds to `127.0.0.1` by default. `vibe ui --bind` accepts only
  an IP literal; DNS hostnames are rejected against rebinding. An optional
  IP/CIDR allowlist restricts clients, while loopback stays allowed.
- A start URL carries a token fragment. Alternatively, a configured dashboard
  password creates an `HttpOnly`, `SameSite=Strict` session cookie after login.
- The password is stored only as a salted PBKDF2-SHA256 hash in `ui.json`;
  `vibe ui password set|clear|status` manages it without argument input, and a
  running dashboard applies the change on the next login.

## Request protection

- Every mutable request requires authentication. `_guard` in `bin/vibe-web.py`
  checks `Host`, `Origin`, and `Sec-Fetch-Site`, which provides the CSRF
  protection. JSON bodies must be objects and are limited to 1 MiB; access logs
  omit query strings, and error messages redact the token.

## Write permissions and gates

- Each project may list allowed write directories in
  `<project>/.vibe/permissions.json`; the defaults are `/tmp/opencode` and the
  project directory. `vibe rights <project> list|add|rm|reset` manages them
  atomically. Runner barriers (Schranken) are global in `<state>/gates.json` and
  may be overridden per project with `REPAIR_ROUNDS`, `ASSIST_ROUNDS`,
  `MAX_RETRIES`, `MAX_PACKAGES`, and `GATE_OVERRIDE`; `vibe gates` shows them.
  In the dashboard gate table each row's help names the valid value range and
  the default from `GET /api/gates` (`entry.default`), and the section hint
  explains that the default comes from the runner, a global value overrides
  the default, a project value overrides global, and an empty project field
  falls back to the global value or default (`GH-418`).

## Sandbox

- `SANDBOX=on|1|true|yes` in `.vibe/project.env` activates bubblewrap. If
  `bwrap` is missing, the run refuses to start rather than falling back
  silently.
- The project-settings status line is derived from actual availability:
  `vibe_sandbox.status()` returns `state` as `unavailable` (no `bwrap`,
  regardless of `SANDBOX`), `active` (`bwrap` present and `SANDBOX` on), or
  `inactive` (`bwrap` present and off), and the UI renders it as "not
  available"/"nicht verfügbar", "active"/"aktiv", or "inactive"/"inaktiv".
  Without `bwrap` the UI never shows "active". The `enabled` flag keeps its
  meaning of the `SANDBOX` value alone, and the UI falls back to it when a
  payload has no `state` field (GH-371).
- The root filesystem is read-only. Writes are limited to permitted project
  directories, configured caches, sandbox state, and explicitly allowed paths;
  `/tmp` is a private tmpfs made read-only, and the project's `.vibe` stays
  read-only so an agent cannot widen its permissions. Network access remains.
- In agent, private-server, and package-verification sandboxes the integration
  project `P` itself is read-only (`--project-read-only`); `P` stays the
  positional project so sandbox state and the opencode database are still
  derived from it. The package worktree and the ephemeral baseline remain
  writable.
- From `P/.git` only `objects`, `refs`, `logs`, and the Git directory of a
  linked worktree are bound writable; `config`, `hooks`, and `info` stay
  read-only. This keeps commits from the worktree working without exposing the
  project's Git configuration or hooks.
- Runner-side Git calls use `-c core.hooksPath=/dev/null`,
  `-c core.fsmonitor=false`, `GIT_CONFIG_NOSYSTEM=1`, and
  `GIT_CONFIG_GLOBAL=/dev/null`; a changed `P/.git/config` blocks the merge.
- Package verification runs with `P` read-only and writes only the worktree and
  baseline; final verification on `P` keeps `P` writable explicitly.
- This is a write boundary, not full isolation: reads are not restricted.
  `vibe sandbox <project> status|on|off|tools|check` inspects and changes it.
- Rendering agent templates preserves the configured subagent permission
  policy (`B7-subagent-permissions`).

### Onboarding, bulk switch, and default

- The security step of the first-run assistant reports availability
  (`linux_bwrap`), the copyable distribution install command for
  `linux_no_bwrap`, and `platform.sudo` from
  `vibe_distro.sudo_available()`. On `linux_no_bwrap` it explains that
  bubblewrap is the only sandbox in Vibe (Podman and Docker are not used as a
  sandbox), names the sudo requirement or the no-admin path (ask an
  administrator or continue without a sandbox), and unconditionally shows the
  `data-nv-sandbox-no-admin` block with the practical consequences: agents
  run without a write boundary, the condition applies to this installation
  while bubblewrap is missing (not only in a test environment), and the ⚠
  header warning remains until a sandbox is active. It additionally shows
  `data-nv-sandbox-prerequisites` (bubblewrap plus admin/sudo, install command,
  admin/IT contact path, and that the sandbox cannot be activated without
  admin rights), `data-nv-sandbox-limits` (no write boundary, writing in home,
  other projects and `.vibe` files, loss of `.vibe` protection and the write
  boundary for runs/package verification, while reading and network stay
  unrestricted even with a sandbox), and `data-nv-sandbox-fallback` (no
  user-local or container-based fallback; Podman and Docker are not a
  sandbox). Windows and macOS show that bubblewrap is the only sandbox, that
  Vibe can run in WSL with bubblewrap, and that macOS currently has no
  sandbox; they never show the Linux-only no-admin block. The step never labels
  an unavailable platform as "off".
- Setup probes report unavailable-without-consent as `security_no_sandbox`
  (waiting, hint naming `bubblewrap` package, `sudo`/admin rights, and the
  administrator/IT contact path or continuing without a sandbox), and
  unavailable-with-consent as `security_unavailable_acknowledged` (done,
  "Sandbox nicht verfügbar: Agenten laufen ohne Schreibgrenze; die Zustimmung
  ist gespeichert."), while available-with-consent keeps
  `security_acknowledged`.
- The header sandbox warning is permanently visible when the platform has no
  available sandbox, independent of consent, and uses the label "Sandbox nicht
  verfügbar – Agenten ohne Schreibgrenze" / "Sandbox not available – agents
  without a write boundary" with the short label "Sandbox nicht verfügbar" /
  "Sandbox not available". The old label "Keine Sandbox aktiv – Agenten ohne
  Schreibgrenze" / "No sandbox active – agents without a write boundary"
  remains for an available platform with consent and no active project sandbox.
- When the security step reports `params.available === false`, the Finish step
  permanently renders `data-nv-finish-sandbox-unavailable` ("Sandbox nicht
  verfügbar" / "Sandbox not available", consequence "Agenten laufen ohne
  Schreibgrenze" / "agents without a write boundary", with a button opening
  the security step), independent of consent and even when the security step
  is done. No such block appears when the sandbox is available.
- `GET /api/setup/security` additionally returns `sandbox_all`
  (`enabled`/`total`/`on` over prepared non-demo projects) and
  `consent_required`; the UI uses the server values and falls back to deriving
  them from projects for older payloads.
- `POST /api/setup/security` accepts `action: sandbox_all` with a boolean
  `enabled`. It switches every prepared non-demo project through
  `vibe_permissions.sandbox_set`, skips unprepared and demo projects, collects
  per-project failures, and persists the result as `sandbox_default` in
  `<state>/settings.json` (`invalid_request` 400, `sandbox_unavailable` 409).
- `sandbox_default` is a real boolean, defaults to `true`, and is not shown in
  the settings UI. New projects already receive `SANDBOX=on` from the
  templates; `false` makes `vibe_projects.apply_sandbox_default` write
  `SANDBOX=off` into an existing `.vibe/project.env`. `true` never re-enables a
  project the user disabled, and a missing project file is never created. The
  hook runs in `vibe init`, `vibe new`, and cloned-project adoption.
- A stored setup consent (`sandbox_consent` in the setup progress file) also
  counts as a waiver: `apply_sandbox_default` writes `SANDBOX=off` into an
  existing project file while the platform provides no sandbox
  (`vibe_sandbox.platform_state()["available"]` is false). The stored `false`
  default takes precedence over the consent branch; without either, or when
  the sandbox is available, the template value stays unchanged. Demo projects
  and missing project files are never touched.
- There is no `sandbox` feature toggle: the project settings Sandbox section
  is always rendered and reachable. The key is removed from `FEATURE_IDS`,
  `SETTINGS_FEATURE_IDS`, the settings function group list and the help map.
- `POST /api/run` reports a sandbox preflight failure as HTTP 400 with
  `ok: false`, the unchanged `Sandbox nicht startbar: …` message and
  `error.code: "sandbox_not_startable"`. The prefix has a single source in
  `vibe_sandbox.SANDBOX_NOT_STARTABLE_PREFIX` and
  `is_not_startable_message`. The dashboard opens a modal dialog (`<dialog>`)
  that shows the server message, offers a "Sandbox für dieses Projekt
  deaktivieren" button and a cancel action, posts `{name, action: "off"}` to
  `/api/sandbox` on confirmation, closes on success, toasts the server answer
  and re-renders the view. In English UI the known German prefix is shown as
  `Sandbox cannot start` while the dynamic detail remains server-provided
  (`GH-418`). On open it focuses the dialog container
  (`tabindex="-1"`) instead of the primary disable button, and the `close`
  event removes it so cancel, success, and ESC share one cleanup path. Other
  run failures keep the existing toast.
- The continue action stays disabled while `consent_required` is true and no
  consent is stored. Consent is not required when the platform is available and
  every prepared non-demo project is already sandboxed (or there are none).

### Fresh Fedora Cloud test path

For a clean system test on a fresh Fedora Cloud image, install bubblewrap with
`sudo dnf install -y bubblewrap`, verify `bwrap --version` and
`bwrap --ro-bind / / -- true`, then open the setup Security step and run
`vibe sandbox <project> status` or `vibe sandbox <project> check`. Repeat
without sudo to confirm the prerequisites/limits/no-fallback blocks, the
permanent unavailable header warning, and the Finish status, including their
display and persistence without consent.

### Assistant sandbox (GH-307)

The independent Vibe Assistant (the global agent with the reserved `vibe`
role used by the support chat) runs in its own bubblewrap context with a
minimal, Vibe-related view instead of an open `$HOME`:

- Read-only: the Vibe installation, `~/.config/opencode`, every registered
  development root from `vibe roots` (projects and their `.vibe` metadata),
  and only the system paths needed to start (`/usr`, `/bin`, `/sbin`,
  `/lib*`, selected `/etc` files, `/proc`, `/dev`).
- Read-write: the Vibe runtime, the assistant work directory
  `<runtime>/assistant-work` (including sandbox-local opencode data), and each
  project's existing `.vibe/tickets.json` so the assistant can file tickets.
  Source code stays read-only.
- Not mounted: `$HOME` itself, `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.config`
  other than `opencode`, host opencode data, and any directory outside the
  allowlist. A configured root that contains `$HOME` or a deny entry aborts the
  sandbox instead of being mounted.
- `vibe_assistant.PathPolicy` is the central deny-first path check: paths are
  resolved with `realpath`, containment uses `os.path.commonpath`, and `..`
  or symlink escapes into a denied area are rejected. Mount sources themselves
  are realpath-resolved and deny-checked, so a symlinked ticket store or
  opencode config cannot bind a secret.
- The sandboxed process starts with `--clearenv` and receives only a controlled
  allowlist of environment variables (`HOME`, a safe `PATH`, locale/terminal
  values when set, the standard proxy variables and the
  `VIBE*`/`XDG_*`/`TMPDIR` values); host secrets in the environment are not
  inherited. The proxy allowlist covers `HTTP_PROXY`, `HTTPS_PROXY`,
  `ALL_PROXY`, `NO_PROXY` and their lowercase variants, trimmed and only when
  set and non-empty (`GH-471`). This is not a full environment pass-through:
  provider keys, `OPENCODE_PASSWORD`, `SSH_AUTH_SOCK`, other host settings and
  the rest of the host environment stay excluded, and proxy values are never
  printed or logged.
- The sandbox is enabled with `VIBE_ASSISTANT_SANDBOX=auto` (default: on when
  `bwrap` is available, off otherwise), `on` (fail closed without `bwrap`) or
  `off`. `VIBE_ASSISTANT_NETWORK=shared` (default) keeps the network for the
  configured LAN MCP endpoints and provider access through the host proxy;
  `isolated` adds `--unshare-net` and still cuts off all network access even
  when proxy variables are set.
- Tool permissions for the assistant agent are generated by
  `vibe_agent_rules.assistant_rules`: read/glob/grep only on mounted paths,
  shell only `vibe *` (plus an explicit read-only allowlist), edit only the
  work directory and ticket stores, and webfetch/websearch/subagent denied.
  `vibe assistant permissions --apply|--reset` applies or restores this on the
  global Vibe agent (with the usual agent backup); the shell permission is not
  the boundary - bubblewrap is.
- `vibe assistant status|check|print-command|run|permissions|audit` is the CLI
  surface, and the support chat wraps its opencode job in the same sandbox.

## Audit log

Tool calls and denials of the assistant are recorded as JSONL in
`<runtime>/assistant-audit.jsonl` (`vibe_audit`): timestamp, session ID
(opencode session or job ID), event, tool, redacted arguments, result size,
decision (`allow`/`deny`) and reason. Values of authorization, token,
password, secret and API-key fields are masked, proxy variable keys
(`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY` and lowercase variants)
are masked, credentials embedded in URLs inside free strings such as `args`
or `reason` (`http://user:pass@host:port`) are replaced by `***`, and long
strings are truncated; the file is owner-only, rotates at 8 MiB, and a write
error or missing module never stops the assistant or a chat job. `vibe
assistant audit [--limit N]` reads it back.

Chat jobs (tool `chat`) additionally record their lifecycle (`GH-476`) without
prompts, complete arguments or secrets:

- `job_start` after job ID and start parameters exist, with `args.job_id`,
  `args.chat_session`, `args.timeout` and `args.timeout_source`.
- `sandbox` with `args.job_id` and `args.chat_session`: `decision="allow"` when
  the assistant sandbox actually wraps the opencode call; `decision="deny"`
  with a short reason when an explicitly enabled sandbox cannot be built (fail
  closed, no process spawn). `off` and `auto` without `bwrap` record no sandbox
  `allow`.
- Exactly one terminal `job_end` per end transition with `args.job_id`,
  `args.chat_session`, `args.state` (`done`/`error`/`cancelled`), `args.code`,
  non-negative `args.duration_s` and a short reason (non-empty for errors,
  timeouts and cancels). Covered ends are normal completion, non-zero exit
  (`job.exit`), stream, spawn and sandbox failures (`job.failed`), timeout
  (`job.timeout`) and cancellation (`job.cancelled`).
- Agent stream `error` events carry `args.job_id` and `args.chat_session` plus
  their redacted short reason.

Arguments and reasons are redacted by `vibe_audit.redact` before writing, so
secret-looking keys and URL credentials never reach the log.

## Secrets

- The sandbox gets its own opencode database. A missing database is created as
  an atomic full schema clone including the credential tables and the migration
  ledger. An existing database keeps its schema and ledger entirely under
  opencode's control; on every start, provider credentials missing from that
  database are copied from the host opencode database with `INSERT OR IGNORE`
  into already-present credential tables: existing sandbox rows keep their
  values, newly connected providers become available inside the sandbox, and
  sessions are never touched. Schema drift inserts only the common columns and
  Vibe never records a migration whose column the sandbox schema lacks
  ([GH-216](../GH-216.md), [GH-155](../GH-155.md)). The host provider
  selection itself has no influence on Vibe behavior.
- The opencode server password is generated into `<runtime>/opencode.password`.
  An inherited `OPENCODE_PASSWORD` is unset before start so it cannot override
  the managed password (`fix-opencode-password-env`).
- Health checks and server reuse ask the local opencode server through
  `vibe.opencode_client`, which sends the password only as an
  `Authorization: Basic …` header. No `curl` subprocess carries the password
  on a command line, so it does not appear in `/proc/*/cmdline`
  ([GH-238](../../GH-238.md)).
- Project GitHub tokens are encrypted under `<state>/github-tokens/`; see
  [GitHub integration](github.md).

## Discrepancy note

SPEC requires auditable logs for security-sensitive actions. The assistant
context now records tool calls and denials in `<runtime>/assistant-audit.jsonl`
(GH-307). Other security-sensitive actions (dashboard requests, project agent
runs) still have no dedicated audit-log implementation; that remains an open
gap, not current behavior.

## Entry points

- CLI: `vibe ui --bind`, `vibe ui password ...`, `vibe rights`, `vibe sandbox`,
  `vibe assistant`, `vibe gates`.
- HTTP: `/api/security`, `/api/setup/security` (onboarding read/bulk switch);
  protected mutable endpoints include `/api/run`, `/api/stop`, `/api/ticket`,
  and `/api/rights`.
- Files: `ui.json`, `settings.json` (`sandbox_default`),
  `<project>/.vibe/permissions.json`, `<state>/gates.json`,
  `<runtime>/opencode.password`, `<runtime>/assistant-audit.jsonl`.

## Records

- Access and login: [AP13](../AP13.md), [AP18](../AP18.md),
  [V-004](../V-004.md).
- Sandbox and write permissions: [AP1](../AP1.md), [F3](../F3.md),
  [F7](../F7.md), [B7-subagent-permissions](../B7-subagent-permissions.md),
  [GH-202](../GH-202.md), [GH-307](../GH-307.md), [GH-337](../GH-337.md),
  [GH-370](../GH-370.md), [GH-411](../GH-411.md), [GH-471](../GH-471.md),
  [GH-476](../GH-476.md), [GH-494](../GH-494.md).
- Data and process safety: [V-003](../V-003.md), [V-005](../V-005.md).
- Keys and secrets: [AP23](../AP23.md),
  [GH-155](../GH-155.md),
  [fix-opencode-password-env](../fix-opencode-password-env.md).
