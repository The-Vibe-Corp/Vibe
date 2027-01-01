# GitHub integration

Status: current as of 2026-12-03 (vibe 0.20.0, repository state). Authority: [SPEC.md](../../../SPEC.md).
History: see the ticket records linked at the end.

GitHub is optional per project: when enabled, Vibe clones repositories, moves
branches, prepares merge requests, and synchronizes issues with the ticket store.
The same integration also serves Codeberg and self-hosted Forgejo instances
through the existing `GITHUB_*` keys (`GH-559`); there are no separate forge
keys, UI fields, or ticket fields. GitHub is the GitHub adaptor of the shared
remote lifecycle described in [Runner and package flow](runner.md); its
observable behaviour and exit codes are unchanged.

## Supported hosts and platform detection

- `github.com` uses the GitHub REST API (`https://api.github.com`).
- `codeberg.org` uses the Forgejo API at `https://codeberg.org/api/v1`.
- Any other Forgejo host uses `<scheme>://<host>/api/v1` derived from the
  `origin` remote URL. An explicitly configured `GITHUB_API` takes precedence
  for the API base.
- The platform (`github` or `forgejo`), host, and scheme are derived from the
  `origin` remote, not from a configuration field. `status()` exposes the
  derived `forge`, `host`, `scheme`, and API base. REST calls to Forgejo use
  `Authorization: token <token>`; GitHub keeps `Bearer`.
- Git and REST work with HTTPS and SSH origins for all supported hosts. Web
  links (merge requests and issues) are built from the configured host, scheme,
  and repository rather than from API `html_url` values.

## Configuration and clone

- `GITHUB_ENABLED`, `GITHUB_REPO`, `GITHUB_API`, `GITHUB_BASE`,
  `GITHUB_AUTO_MERGE`, and the `GITHUB_ISSUES_*` keys live in
  `<project>/.vibe/project.env`; without an enabled link and `origin`, GitHub
  behaviour is deliberately skipped.
- The package branch pattern and the Git identity are per-project keys in
  `<project>/.vibe/project.env` and editable in the Git & GitHub section of the
  project settings tab while GitHub is enabled (`GH-360`):
  `PACKAGE_BRANCH_PATTERN` accepts `{owner}`, `{id}`, and `{slug}` and must
  yield a valid branch name with `[a-z0-9-]` per segment;
  `GIT_AUTHOR_NAME`/`GIT_COMMITTER_NAME` and
  `GIT_AUTHOR_EMAIL`/`GIT_COMMITTER_EMAIL` are written together as one Git
  name and one Git e-mail. Defaults are prefilled from the configured
  identity, the local git config, or the owner of `GITHUB_REPO`.
- `POST /api/github` with `action=settings` validates these values and writes
  them in one atomic update; invalid values are rejected with a clear message
  and no partial write.
- The runner sources `project.env` with `set -a` and exports the `GIT_*`
  identity keys into its git subprocesses, so merge commits use the
  configured identity without sandbox-specific workarounds.
- `vibe clone <url> [name] [--branch <branch>]` checks out the repository,
  adopts it with the local template defaults, and records a repository with an
  `owner/name` slug on `github.com`, Codeberg, or a supported Forgejo host as
  enabled with `GITHUB_ENABLED=1` and `GITHUB_REPO=<owner/name>` (`AP8`,
  `GH-559`). The platform is later derived from the origin; no forge key is
  written.
- Initial checkout in the Nova home view or `POST /api/clone` accepts an
  optional token for private repositories on GitHub, Codeberg, and self-hosted
  Forgejo hosts (`GH-480`, `GH-559`). The token is passed only through the
  process environment to the clone and stored encrypted as the new project's
  token; follow-up Git calls resolve it through the existing credential chain,
  where an environment `GITHUB_TOKEN`/`GH_TOKEN` still takes precedence. The
  token is removed again with the target folder if checkout or adoption fails.
  A token supplied for a `file://` or otherwise unsupported remote is rejected
  before any clone; the token never appears in argv, project files, HTTP
  responses, or error messages.
- Git credential helpers are scoped to the configured forge host: a Forgejo
  project configures `credential.<scheme>://<host>.helper`, GitHub and
  unconfigured projects keep `credential.https://github.com.helper`. A clone
  scopes the helper to the clone URL's host only when a token is supplied
  explicitly; a fallback credential from the project or global chain keeps the
  default `github.com` scope and is never offered to another clone host. The
  token itself is still passed through the environment, never in argv.

## Tokens

- Precedence for credentials is environment `GITHUB_TOKEN`/`GH_TOKEN`, then the
  project token, then the legacy global token.
- A project token is stored encrypted under
  `<state>/github-tokens/<project-digest>.json`; the master key is
  `<state>/github-token.key`. Encryption uses scrypt key derivation and
  AES-256-GCM for new entries; older version-1 HMAC-stream payloads remain
  readable. Permissions are 0600 best effort.
- Stored tokens are sent only to the API of the configured forge project
  (official `api.github.com` for GitHub, the derived or explicitly configured
  Forgejo API otherwise) and to Git URLs of that host, never to other hosts.
  Tokens are masked in logs and errors.

## Status and branch operations

- `vibe github status` shows the remote and REST view. `connection()` uses
  `ls-remote` and a REST `GET` without merging or pushing; it returns findings
  instead of raising.
- `branches`, `fetch`, `pull`, `push [branch]`, and `checkout <branch>` cover
  branch work. Push sets the upstream and supports a target refspec
  `<branch>:<target>`; checkout refuses uncommitted changes and branches held by
  another worktree.
- `pr` creates a merge request only with explicit confirmation. `test` checks
  the configured connections; `link`/`unlink` manage the remote. The Git &
  GitHub link button builds the clone URL from the configured host and scheme,
  defaulting to `https://github.com` for older views.
- Merge requests use `/repos/<owner>/<repo>/pulls` on both platforms. Forgejo
  squash-merges through `POST .../pulls/<n>/merge` with `{"Do": "squash"}` and
  reports `merged`/`merged_at`; a conflict (405/409 or `merged: false`) is
  reported as a conflict. `pr_url` values and UI links use
  `<scheme>://<host>/<owner>/<repo>/pulls/<n>`.

## Runner integration

- Before a package, `pull_integration` fetches `origin` and fast-forwards the
  integration branch. It creates no merge commits and never raises.
- On package completion, `integration_state` blocks a stale or diverged branch
  before anything is pushed. `complete_package` then pushes the package branch
  and creates a merge request against the configured base (`B16`).
- With `GITHUB_AUTO_MERGE=1`, the runner may squash-merge the approved request
  through the REST API; otherwise the request stays open for the owner. In
  PR-only mode the owner merges it and then closes the package from the Nova
  detail (`Paket abschließen`) or with `vibe package close <project> <id>`;
  the close path verifies the merge before it removes the worktree and branch
  (`GH-180`).

## Failure handling

- Expected operational failures are returned as findings, not raised:
  `integration_state` and `ensure_mergeable` block with a message,
  `complete_package` and `merge_pull_request` report `ok=False`,
  `merged_pull_request` reports `found=False`, and an unresolvable state
  directory falls back to `<home>/.local/state/vibe`. Messages stay masked;
  no token is disclosed.
- Unexpected programming errors are not converted into findings. They
  propagate to the caller so a defect stays visible instead of looking like a
  normal result (`GH-186`).

## Issues

- `vibe github issues-sync` performs one bidirectional sync (`GH-47`). It
  imports new issues, maps labels to local states (`ready` becomes `open`), and
  pushes changes back for runnable tickets. Deleting a linked ticket closes the
  issue on a best-effort basis and records a tombstone.
- Done tickets are not reopened by remote label changes alone while their
  issue stays open (`GH-48`); a ticket that was completed by a run keeps
  `done`. A genuine reopen on GitHub is picked up by the next sync (`GH-544`):
  once sync has observed the linked issue `closed` (which sets the ticket
  `done`), a later `open` state derives the local state from the labels again
  (`ready` becomes `open`, `in-progress` becomes `in-progress`, otherwise
  `draft`) and keeps the previous proof fields (`commit`, `test`, costs). The
  same applies to tickets whose `test` field still carries the former
  closed-sync note `GitHub-Issue #<n> geschlossen`. Closing the issue again
  sets the ticket back to `done`. The detail panel of a done ticket offers
  `Ticket wieder öffnen` (`GH-544`): without a GitHub link the ticket becomes
  `open`; with an active issue sync the issue is patched to `state: open` with
  labels matching the state derived from the remote labels, so the next sync
  keeps it open. Proof fields stay unchanged. In status reporting, a package
  with completed proof is reported as done rather than blocked or waiting for
  merge (`B3-wartet-auf-merge`).
- Since GH-275, work-package cards of a GitHub-linked project show a small
  link icon behind the ticket number that opens the corresponding issue in a
  new tab, for every package type and status. The issue number comes from the
  ticket's `github` field or from a `GH-<n>` ID. On Forgejo projects the link
  is built from the configured host, scheme, and repository
  (`<scheme>://<host>/<owner>/<repo>/issues/<n>`); older views without host
  information default to `https://github.com` (`GH-559`).
- Forgejo issue sync lists with `state=all`, `limit`/`page` pagination, and
  filters the assignee client-side. Labels are resolved to Forgejo label IDs
  and missing labels are created before they are attached; pull requests are
  excluded from the issue list.
- In the Nova UI the single `Sync issues` button is a top action of the project
  detail view, next to the ticket-creation actions (`GH-128`). The header is
  shared by all project tabs, so the button is visible above the Work board as
  well as on the other tabs. It is shown only with the GitHub feature enabled
  and the project issue-sync opt-in turned on; the Git & GitHub settings
  section keeps the
  the opt-in, labels and explanation, but no second sync button.

## Discrepancy note

`AP05.md`'s local-mode merge description belongs to the runner flow, described
in [Runner and package flow](runner.md), not to GitHub mode.

## Entry points

- CLI: `vibe clone`, `vibe github status|token|link|branches|fetch|pull|push|checkout|test|issues-sync|pr`.
- UI: `Sync issues` in the project header actions on the Work tab (`GH-128`).
- HTTP: `/api/clone`, `/api/github`.
- Files: `<project>/.vibe/project.env`, `<state>/github-tokens/`,
  `<state>/github-token.key`.

## Records

- Clone, connection, and preparation: [AP6](../AP6.md), [AP8](../AP8.md),
  [AP12](../AP12.md), [B8](../B8.md).
- Tokens and authentication: [AP9](../AP9.md), [B7](../B7.md).
- Finished packages: [B16](../B16.md).
- Per-project package branch pattern and Git identity: [GH-360](../GH-360.md).
- Issues: [AP3-Korbat](../AP3-Korbat.md), [GH-47](../GH-47.md).
- Exception handling in the GitHub module: [GH-186](../GH-186.md).
- Codeberg and Forgejo hosts in the existing GitHub integration: [GH-559](../GH-559.md).
