# MCP servers

Status: current as of 2026-12-31 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

Vibe manages Model Context Protocol servers in the opencode configuration
files. Server definitions are read and written in the file that opencode
itself would use first. No opencode target version is assumed or checked; the
installed CLI and the file contents are the only source of truth.

## Configuration files

Candidates are checked in this order and the first existing file wins:

1. `opencode.json`
2. `opencode.jsonc`
3. `.opencode/opencode.json`
4. `.opencode/opencode.jsonc`

The global base is `~/.config/opencode`; a project's base is its root. If none
exists, the first candidate is created when a server is written. The layout is
detected as `servers`, `classic`, or `unknown` from the file contents alone:
`mcp.servers` selects `servers`, direct server objects under `mcp` select
`classic`, mixed or unrecognized blocks are `unknown`, and an empty or missing
block defaults to `servers`.

## Schema

Vibe does not enforce a schema-version field whitelist. A server entry keeps
whatever fields the file already contains, and unknown fields are accepted
both in existing entries and in new drafts. Structural checks apply:

- `type` must be `local` or `remote`;
- local: `command` is a non-empty list of non-empty strings, `cwd` is text;
- remote: `url` uses `http://` or `https://`, `oauth` is `false` or an object;
- `environment` and `headers` are string-to-string maps;
- `enabled` and `disabled` are booleans;
- `timeout` is a positive integer (milliseconds, not a boolean) or an object
  with positive integers for `startup`, `catalog`, and `execution`.

## Enabled state

`enabled` and `disabled` are dual keys for the same state. A server is inactive
when `disabled` is `true` or `enabled` is `false`; all other combinations are
active. Reads expose both keys as exact negations of each other. Saves and
toggles write both keys consistently, and saving merges missing fields from the
existing entry so unknown or current-schema fields survive an edit. When the
client does not send either key, the previous state is kept (new servers
default to active).

Toggling without an explicit target state flips the stored state in the
configuration file. The `POST /api/mcp` toggle response reports the resulting
state as a boolean `enabled` field; the dashboard card adopts that value (or
falls back to reloading `GET /api/mcp`) instead of flipping its local copy, so
the card, the API, and the file agree after a click and after a page reload.

## Editing

- Writes preserve JSONC formatting and comments around the edited member. Only
  the changed server entry is replaced.
- When the server type does not change, every field of the existing entry that
  the client did not supply is preserved, including object `timeout`,
  `codemode`, `protocol`, `pool`, and unknown fields.
- Secrets in `environment`, `headers`, `url`, and `oauth.clientSecret` are
  masked as `***` in listings and responses. On save, masked values are
  restored from the previous entry; a value that cannot be restored
  unambiguously is rejected.
- Backups are written with an expected digest, so a concurrent external change
  is detected instead of overwritten.

## Connection test

- The test only performs the MCP `initialize` handshake and `tools/list`. It
  never invokes a functional tool.
- A persisted server that is disabled is refused before any process start or
  HTTP request. An explicit draft entry can still be tested.
- Local servers are started over stdio; remote servers use Streamable HTTP.
- Limits: timeout 5–90 s for local and 5–60 s for remote, at most 200 tools,
  4 MiB over stdio, 1 MiB over HTTP.
- Test processes are stopped as a process group, including children.
- The result distinguishes missing executable, timeout, DNS/TLS, HTTP,
  authentication, protocol, and invalid-configuration failures.

## Runner enforcement

The package runner makes a disabled server impossible to call for every
opencode run:

- It reads disabled servers from the global configuration, the project
  configuration, and any existing `OPENCODE_CONFIG_CONTENT`.
- It injects a secret-free stub for each disabled server into
  `OPENCODE_CONFIG_CONTENT`: a local stub with `/bin/false`, or a remote stub
  pointing at `http://127.0.0.1:1/`. Commands, URLs, headers, environment, and
  OAuth data are never copied.
- Later configuration files win: an active entry in a later disk base clears
  an earlier stub. An inherited active entry in `OPENCODE_CONFIG_CONTENT`
  cannot re-enable a server that the global or project configuration on disk
  disabled, while a disabled inline entry still adds its stub.
- Because the inline configuration applies to both `opencode run` and the
  private server, the stubs take effect in both start paths.
- While stubs exist, the runner does not reuse an already running shared
  opencode server; it starts its own server with the same inline
  configuration.

The residual boundary is managed or system configuration that opencode reads
outside the vibe-managed files, and an agent with shell access that rewrites
the configuration itself.

## Entry points

- CLI: `vibe mcp list|show|test|on|off|rm|backups|restore [name]
  [global|<project>]`.
- HTTP: `/api/mcp`, `/api/mcp_entry`.

## Records

- [V-007](../V-007.md) — opencode compatibility adapter
- [V-013](../V-013.md) — lossless MCP configuration editing
- [V-014](../V-014.md) — robust and bounded MCP connection tests
- [GH-224](../GH-224.md) — disabled servers cannot be called
- [GH-418](../GH-418.md) — MCP editor save label distinguishes it from other save buttons
- [GH-539](../GH-539.md) — dashboard toggle persists the flipped state and shows the reported server state
