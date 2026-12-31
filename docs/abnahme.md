# Manual acceptance

This guide describes the manual acceptance of the Vibe starter, desktop entry,
and dashboard lifecycle in a host-neutral, reproducible way. It does not
replace the automated test suite; it covers the cases that are only meaningful
with a running system, a desktop environment, and (when configured) a real
container.

## Test isolation

Always isolate a manual acceptance run from any productive Vibe installation:

- Use a temporary `HOME` and a temporary Vibe workspace (`VIBE=<workspace>`),
  or a dedicated profile/configuration directory. Do not point the test at
  personal projects or the running installation.
- Use dedicated ports via `VIBE_UI_PORT=<dashboard-port>` (and a separate
  OpenCode port if needed) that are not used by any productive instance.
- If a container is part of the test, configure a dedicated test container
  `<test-container>` rather than a container used for daily work.
- Keep test artifacts (logs, desktop entry, workspace) separate from the
  productive profile.

## Container behavior

Vibe assumes no container by default. A container is used only when one is
explicitly configured through the configuration file key `container` or the
environment variable `VIBE_CONTAINER`. Without that configuration the starter
runs the dashboard directly in the current environment.

When a container is configured and the starter is not already inside a
container, `start` enters `<container>` through Distrobox before starting the
dashboard. When already inside a container, or when no container is
configured, no `distrobox enter` is invoked.

## Prerequisites

- A Linux host with Python 3, `git`, `tmux`, and `flock`.
- A desktop session with a browser and a start menu (for the desktop entry).
- `desktop-file-validate` for the static desktop-entry check.
- Optional: Distrobox and a configured test container `<test-container>` if
  the container cases are to be exercised.

Version numbers are intentionally not pinned here; record the versions actually
observed in the run report for traceability.

## Cases

Use placeholders for all environment-specific values: `<container>`,
`<test-container>`, `<dashboard-port>`, `<workspace>`, and `<home>`.

| Case | Setup and action | Expected result |
| --- | --- | --- |
| Starter starts everything | Container configured and stopped, dashboard stopped; run `python3 scripts/vibe_starter.py start`. | The configured container `<container>` is started, the dashboard is started on `<dashboard-port>`, the browser opens with a token URL, and `/api/health` reports healthy. Without a container configuration, the same command starts the dashboard directly without entering a container. |
| Dashboard already running | Dashboard running on `<dashboard-port>`; run the starter again. | Only the browser opens; no second dashboard session starts and the URL is identical. |
| Desktop file | Install the desktop entry into a temporary `HOME` with `python3 scripts/vibe-desktop.py install` and inspect the generated `.desktop` file. | `desktop-file-validate` exits 0 for the normal path and for paths containing spaces, an umlaut, `$`, an apostrophe, and parentheses. |
| Container off/on (configured only) | With a configured container `<test-container>`, stop the container (if the host allows it) and run `start`; then run `start` again while the container and dashboard are running. | When the container is stopped, the starter enters and starts it. When it is already running or the dashboard is running, the starter does not start a second container session and leaves unrelated containers untouched. |
| Double-click | Trigger two parallel starter invocations (for example a double-click on the menu entry). | Exactly one dashboard session is started; two browser openings occur. |
| Token change | Note the current token URL, stop the dashboard, and start it again. | A new token and a new URL are issued; the old token does not appear in logs and is rejected. |
| Foreign service | Bind a non-Vibe service to `<dashboard-port>` (or the configured dashboard port) and run `start`. | Exit code 1, a message identifying a foreign service, and no browser window. The foreign service is not adopted as Vibe. |
| Start error | Make the dashboard CLI exit non-zero during start (for example by an invalid test configuration). | Exit code 1, an error on stderr, a desktop notifier entry, a cleaned log without the access token, and no browser window. |
| Stop action | With one tested dashboard running, invoke the stop action. | Only the tested dashboard is stopped; other instances, ports, and the configured container remain unchanged. |
| Stop when absent | With no dashboard running for the tested runtime, invoke `status`/stop. | Exit code 0 and the message that Vibe is not running and nothing was stopped. |

## Evidence and limitations

- Record the observed environment (host, container tooling, versions) in the
  run report instead of hard-coding it here.
- Browser and notifier behavior may be verified with stubs; a real click in a
  desktop start menu and real desktop notifications are not part of every run.
- Do not trigger paid model requests, OAuth logins, or productive MCP calls
  during the manual acceptance.
- The access token must never appear in logs or reports.

## Related documents

- `docs/features/current/install-release.md` — starter, setup, and release
  behavior.
- `docs/checkliste.md` — acceptance checklist.
- `docs/betrieb.md` — operation, diagnostics, installation, and release.
- `docs/grenzen.md` — known limits and unsupported functions.
