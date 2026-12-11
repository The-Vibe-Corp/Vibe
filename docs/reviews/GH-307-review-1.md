# Independent Review — GH-307 (Assistant-Sandbox)

Round 1, reviewed against starting commit `5101534`.

## Summary

The package implements the requested assistant sandbox coherently: a
runtime-derived mount list with an explicit allowlist, a central deny-first
path policy, fail-closed bwrap argument construction, scoped assistant
permissions, an audit log, chat integration and a CLI. However, three
security/functional defects in the OS-boundary and permission layers require
correction, and the real-bubblewrap end-to-end evidence is absent in this run.

**Finding counts:** Critical 0 · High 1 · Medium 2 · Minor/suggestions 4.

## Blocking findings (required fixes)

### F1 — HIGH — Ticket-store (and opencode-config) mount sources are not realpath-resolved or deny-checked: a symlink can bind a host secret into the sandbox

**Location:** `src/vibe/vibe_assistant.py:136-154` (`_ticket_stores`), `:166-167`
(`add`/`_norm`), `:171-172` (opencode config), `:206-209` (adding stores as
`rw`), compared with the guard at `:177-190`, which only protects project
roots.

**Evidence:** `_ticket_stores()` builds the path with `os.path.join` and
accepts it when `os.path.isfile(store)` (which follows symlinks), storing
`_norm(store)` (abspath+expanduser only, no realpath). `mount_spec()` adds it
as `add(store, store, "rw")`, again without a deny-first check. bwrap resolves
the `--bind` source, so a `.vibe/tickets.json` symlink inside a registered
project (e.g. to `~/.ssh/id_rsa`) becomes a read-write bind of the target at
the sandbox path. The same root cause applies to `~/.config/opencode` if that
directory is a symlink. `PathPolicy` uses realpath but is a softer layer and is
not applied to mount sources.

**Why it blocks:** The ticket requires `..` tricks and symlink escapes to fail
and `$HOME`/secrets never to be mounted. A cloned or malicious project with
such a symlink defeats both guarantees.

**Correction:** Resolve every mount source with `os.path.realpath`, reject or
skip ticket stores whose realpath leaves the owning project root, apply the
deny-first guard to realpaths, and add a regression test with a symlinked
ticket store.

### F2 — MEDIUM — The sandboxed process inherits the entire host environment

**Location:** `src/vibe/vibe_assistant.py:599` (`os.execvpe(...)`),
`:433-436` (`--setenv` for only 9 keys); `src/vibe/vibe_chat.py:542-552`
(`_spawn` passes no `env=`).

**Evidence:** bwrap does not clear the inherited environment; only HOME,
VIBE, VIBE_INSTALL, VIBE_RUNTIME, VIBE_STATE, XDG_* and TMPDIR are overridden.
Provider API keys, `OPENCODE_*`, `VIBE_TOKEN`, cloud credentials and
`SSH_AUTH_SOCK` remain visible inside the sandbox, with the network shared by
default.

**Why it blocks:** The goal is a hard boundary on reachable resources and
secrets. Filesystem mounts are restricted, but the environment is a parallel
secret channel for a prompt-injectable assistant.

**Correction:** Use `bwrap --clearenv` and re-add only required variables
(including a controlled PATH) via `--setenv`, or filter secret-like keys before
exec; extend the bwrap-argv test to assert no unrelated host variable is
present.

### F3 — MEDIUM — `assistant_rules` grants `edit` on write directories without the recursive `/**` pattern

**Location:** `src/vibe/vibe_agent_rules.py:111-113`.

**Evidence:** Every other directory-scoped edit grant adds both `<dir>` and
`<dir>/**` (`_edit_rules`), and `assistant_rules` itself adds `path + "/**"`
for read/glob/grep. The work directory needs the recursive pattern for editing
files inside it.

**Why it blocks:** Legitimate edits inside `<runtime>/assistant-work` would be
denied by opencode although the OS layer permits them, contradicting "fully
usable inside the sandbox".

**Correction:** Add `("edit", path + "/**", "allow")` per write path and extend
the test.

## Non-blocking suggestions

1. Add focused tests for the explicit-enable fail-closed path, denied `run()`
   chdir, concurrent audit writes (flock), and CLI `run`/`audit`.
2. Align the module docstring with `wrap()`: in `auto` mode without bwrap the
   argv is unchanged, contrary to the strict fail-closed wording.
3. Rotation happens before the append lock; tighten it under `flock`.
4. The network acceptance criterion ("non-configured hosts unreachable") is
   not met with the default shared network; variant 8 is explicitly out of
   scope, so this needs owner acceptance rather than being treated as
   verified.

## Verification assessment

Supplied, not re-run by the reviewer: quick exit 0, package exit 0, full exit 0
green, 37 OK and 12 OK (4 skips) for the GH-307 suites. The decisive
OS-boundary criteria are therefore supported by unit-level derivation and code
inspection only; the real-bwrap cases were skipped in the nested runner
sandbox. Fixture hygiene (temp HOME/runtime, fake tools, no model or MCP calls)
is compliant. Docs, manifest and the German Trillium page are in place.

Verdict: CHANGES REQUIRED
