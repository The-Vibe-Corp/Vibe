<div align="center">

# Vibe

**The local development hub for AI-assisted software projects.**

Vibe brings projects, agents, models, MCP servers, agent runs, verification, and diagnostics together in a locally hosted web interface and CLI.

[![License](https://img.shields.io/github/license/The-Vibe-Corp/Vibe?style=flat-square)](./LICENSE)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20Windows%20%7C%20macOS-blue?style=flat-square)](docs/INSTALLATION.md)
[![Contributing](https://img.shields.io/badge/contributions-welcome-brightgreen?style=flat-square)](./CONTRIBUTING.md)
[![Security](https://img.shields.io/badge/security-policy-available-informational?style=flat-square)](./SECURITY.md)

[Features](#features) ·
[Quick start](#quick-start) ·
[Documentation](#documentation) ·
[Architecture](#architecture) ·
[Contributing](#contributing)

</div>

---

## What is Vibe?

Vibe is a **local development hub** for AI-assisted software projects. Instead of managing agents, models, MCP servers, tickets, logs, and verification across separate tools, Vibe brings these building blocks into one organized workspace.

Vibe is **not an AI harness**. It works with external, interchangeable harnesses through isolated execution and configuration interfaces. OpenCode is a supported harness.

Vibe is designed for consultants, product owners, project managers, and anyone who wants to build reliable software without needing deep development expertise. Users describe goals, requirements, and feedback, while technical configuration, agent runs, and verification remain visible and controllable.

## Features

| Area | What Vibe provides |
|---|---|
| **Projects** | Manage development directories, recognize projects through Git metadata or Vibe configuration, and show status, branch, changes, open work packages, run status, and the latest commit. |
| **Work packages** | Manage tickets, bugs, feedback, and work packages locally, including status, acceptance criteria, evidence, and integration. |
| **Agents** | Create, edit, copy, and delete global and project-specific agents, and assign them through configurable roles. |
| **Models** | Manage and assess models from multiple providers and assign them to agents and team members. |
| **MCP servers** | Manage local and remote MCP servers, test connections, and inspect available tools. |
| **Agent runs** | Start, observe, attach to, selectively stop, and run agents concurrently across projects. |
| **Verification** | Configure package and integration verification as separate gates and document supporting evidence. |
| **Diagnostics** | Check operating system, containers, Python version, ports, write permissions, and optional tools. |
| **Local first** | Source code, installation, and runtime data remain separate; users retain control of local data, credentials, and project sources. |

These capabilities follow the binding product specification in [`SPEC.md`](./SPEC.md).

## Screenshots

<img src="docs/screenshots/dashboard-dark.png" alt="Vibe Home view in dark theme with pinned and unpinned demo projects, run state and open work item counts" width="900">

*The Home view with fictional demo data: pinned and unpinned projects with their type, run state, open work items, and quick actions.*

More views of the work package board, run output, agents, models, MCP servers,
and costs are in the [screenshot gallery](docs/SCREENSHOTS.md).

## Quick start

Vibe needs Python 3.8 or newer. Git, `tmux`, and `flock` (util-linux) are required for the full workflow, and `curl` is used for connectivity checks. Optional: Docker, Podman, Toolbx, or Distrobox for containerized environments. The installer checks the mandatory tools and prints copyable commands for your operating system when something is missing.

### Before you start

The installer leads you through this checklist step by step. It checks Python and Git first, prints the matching command or download hint for anything missing, and asks for your consent before installing a tool. Copy the install command for your system; success means the installer starts Vibe and your browser opens.

On a machine without a display or browser (for example a remote VM or a headless server), pass `--no-start` to the installer and start the dashboard afterwards with `vibe ui`. See [Vibe on a remote VM or headless](#vibe-on-a-remote-vm-or-headless).

- **Linux:** Python 3.8 or newer, Git, and a terminal. Copy `bash install-vibe.sh`; at the end your browser opens the Vibe dashboard.
- **Windows:** Python 3.8 or newer (add it to `PATH`), Git for Windows, and PowerShell. Copy `.\setup-vibe.cmd`; at the end your browser opens the Vibe dashboard.
- **macOS:** Python 3.8 or newer, Git (for example through the Xcode Command Line Tools), and Terminal. Copy `bash install-vibe.sh`; at the end your browser opens the Vibe dashboard.

### 1. Install

The Linux entry point is `install-vibe.sh`. Without `VIBE`, the installer proposes the documented default workspace `~/vibe-workspace`; it uses that path only after confirmation or with `--yes` in non-interactive mode. An existing `VIBE` value or configuration always wins.

```bash
git clone -b dev https://github.com/The-Vibe-Corp/Vibe.git
cd Vibe
bash install-vibe.sh
```

`dev` is the default and integration branch of the repository; `-b dev` selects it explicitly and also applies when cloning a fork or mirror such as `github.com/m0p/Vibe`.

On Windows, run `.\setup-vibe.cmd` instead. The installer language follows the system (`LANG` on Linux, the UI language on Windows) and falls back to English; `--lang de|en` overrides it. Use `--no-start` to skip the automatic start.

When installation succeeds, the installer starts Vibe, waits for `/api/health`, and opens the setup assistant in your browser at `http://127.0.0.1:8787/#/setup`. If the dashboard does not become ready, it prints the address to open manually.

### 2. Open the dashboard

Vibe binds to loopback by default; an explicitly configured network bind address must be an IPv4 address literal (or `localhost`), not a DNS hostname or IPv6 address. Open the address printed by the installer, or run `vibe ui` to start the dashboard and print its URL. A running dashboard opens in the browser instead of being started twice.

### Vibe on a remote VM or headless

On a remote VM or any machine without a display or browser, install without starting the dashboard and browser:

```bash
bash install-vibe.sh --no-start
```

Start the dashboard separately with `vibe ui`. It binds to `127.0.0.1:8787` by default, so it is not reachable from your own computer directly. Forward the port over SSH and open the dashboard locally:

```bash
ssh -L 8787:127.0.0.1:8787 user@vm
```

Then open `http://127.0.0.1:8787/` in the browser on your own computer.

For access from the local network, start the dashboard with `vibe ui --bind <IPv4-literal>`, for example `vibe ui --bind 192.168.1.20`. The bind address must be an IPv4 address literal (or `localhost`), not a DNS hostname or IPv6 address; an IP/CIDR allowlist can restrict clients, and loopback remains allowed. Set a dashboard password before exposing a network bind address. Public remote access to the dashboard over the internet is out of scope; use loopback with an SSH tunnel or a local network bind. See [docs/SECURITY.md](docs/SECURITY.md) for the access rules.

#### Access token and password

`vibe ui` prints the dashboard URL with the access token in the fragment, for example `http://127.0.0.1:8787/#t=<token>`. The token is stored in `<workspace>/_logs/web.token` (or `$VIBE/_logs/web.token`; the default workspace is `~/vibe-workspace`) and is regenerated on every dashboard start. If you no longer have the terminal output, read the token from that file. Alternatively, set a login password with `vibe ui password set` (`vibe ui password status` shows whether one is set, `vibe ui password clear` removes it); the login form then accepts either the password or the token.

### 3. Set up OpenCode

The setup assistant asks for OpenCode only as the harness. Install it with `npm install -g @opencode/cli` or as a system package, then connect a model provider. If the global npm prefix is not writable, install it user-locally with `--prefix ~/.local`: the installer prints the prefixed command (run it yourself or use `--install-deps`), the setup assistant's *Install now* chooses the command matching the write permissions after its consent dialog (directly `--prefix ~/.local` when the global prefix is not writable), a separate *Install locally* button offers the user-local install, and Vibe recognizes the launcher in `~/.local/bin` without a restart:

- Add an API key with `vibe keys add <name> --provider <provider>` and select it with `vibe keys select <name>`, or
- sign in through OpenCode with `opencode auth login` (or `/connect` inside OpenCode).

Choose a model in the assistant step or list available models with `vibe models`. See [docs/OPENCODE.md](docs/OPENCODE.md) for installation, sign-in, sandbox, and token handling.

### 4. Create project

The assistant's development-folder step adds the folder that contains your Git projects; Vibe scans it without running project commands. The first-project step creates a project and opens the project assistant. You can also add development folders from the Home view.

### 5. Start work package

The first-work-package step creates a ticket with a title, a goal, and acceptance criteria. Configure `VERIFY_PACKAGE` and `VERIFY_FULL` in the project settings, then start the run. Vibe shows the live output and verification, and integrates the result through a merge or pull request.

The setup assistant (`#/setup`) is reachable at any time from the header and the Home view. Its six steps and screenshots are described in [docs/INSTALLATION.md](docs/INSTALLATION.md); the German [handbook](docs/handbuch.md) covers the same flow in German. For workspace paths, containers, updates, and rollback behavior, see [docs/INSTALLATION.md](docs/INSTALLATION.md).

## Documentation

| Document | Contents |
|---|---|
| [Installation](docs/INSTALLATION.md) | Installation, updates, workspace, Windows, Linux, and containers |
| [Configuration](docs/CONFIGURATION.md) | Workspace, runtime data, projects, teams, and migration |
| [Agents](docs/AGENTS.md) | Global and project agents, roles, permissions, prompts, and runs |
| [Models](docs/MODELS.md) | Providers, model selection, pricing, availability, and assessment principles |
| [MCP servers](docs/MCP.md) | Local and remote MCP servers, connection checks, transports, and secrets |
| [OpenCode setup](docs/OPENCODE.md) | Install OpenCode, sign-in methods, sandbox, and OAuth tokens |
| [Workflows](docs/WORKFLOWS.md) | Tickets, work packages, agent runs, verification, and integration |
| [Screenshots](docs/SCREENSHOTS.md) | Gallery of projects, work packages, runs, agents, models, MCP, activity, and costs in light and dark themes with demo data |
| [Development](docs/DEVELOPMENT.md) | Repository structure, tests, quality criteria, and contributions |
| [Security](docs/SECURITY.md) | Local data ownership, authentication, secrets, sandboxing, and auditing |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Diagnostics, common issues, logs, and safe remediation |
| [Handbuch (German)](docs/handbuch.md) | German user manual: daily operation, setup assistant, and glossary |
| [Checkliste (German)](docs/checkliste.md) | German acceptance checklist with prerequisites, commands, and results |
| [Grenzen (German)](docs/grenzen.md) | German known limits and functions that are not promised |

## Architecture

Vibe deliberately separates **project source code**, **installation**, and **runtime data**. Updating one layer must not overwrite the others.

```text
Project sources ──► Vibe workspace ──► Agent runs ──► Verification ──► Integration
       │                 │                │                │                 │
       └── Git / files   └── Configuration └── Harness      └── Evidence      └── Merge / PR
```

Core concepts:

| Term | Meaning |
|---|---|
| **Project source** | Source code in a Git repository |
| **Installation** | The deployed, executable Vibe application |
| **Runtime data** | Settings, logs, tokens, backups, and status records |
| **Global agent** | An agent available to all projects |
| **Project agent** | An agent available only within one project |
| **MCP server** | A service that provides tools through MCP |
| **Agent team** | A named combination of agents with optional per-member model overrides |
| **Agent run** | Execution of a work package through a harness supported by Vibe |
| **Dashboard** | The Vibe web application |
| **Runner** | The Vibe-managed process that coordinates work packages, Git workspaces, verification, and closing actions |

These definitions come from the product specification.

## Workflows

Vibe coordinates the path from an idea to an integrated change:

1. **Register a project** — Add a development directory or recognize an existing project.
2. **Capture a requirement** — Create feedback, a bug report, or a work package.
3. **Select agents** — Assign appropriate coder and reviewer agents through roles.
4. **Start execution** — Run the work package through a supported harness.
5. **Review the result** — Inspect live logs, verification logs, and supporting evidence.
6. **Complete integration** — Merge locally or create a GitHub pull request when configured.

A commit alone does not prove acceptance: completing a work package requires satisfied acceptance criteria and appropriate supporting evidence.

## Security and data ownership

Vibe is local-first. The web server binds to loopback by default, authenticated mutating API requests are required, and tokens must never appear in access logs or error messages.

Key principles:

- Users retain control of local data, credentials, and project source code.
- Security-sensitive actions are visible, subject to limits, and recorded in auditable logs.
- Credentials do not belong in agent files or this repository.
- Project check commands and MCP programs are treated as trusted-code execution.
- Files are written atomically, and concurrent changes are detected.
- API keys, tokens, global configurations, and personal agents are never automatically added to Git.

See [docs/SECURITY.md](docs/SECURITY.md) and [`SECURITY.md`](./SECURITY.md) for details.

## Project structure

```text
Vibe/
├── .github/               # GitHub configuration and workflows
├── bin/                   # Executable entry points
├── data/                  # Static or bundled data
├── docs/                  # Project and user documentation
├── scripts/               # Setup, maintenance, and helper scripts
├── templates/             # Project and configuration templates
├── tests/                 # Unit, integration, and browser tests
├── install-vibe.sh        # Linux entry point for installation and updates
├── setup-vibe.cmd         # Windows entry point
├── SPEC.md                # Binding product specification
├── CONTRIBUTING.md        # Contribution guidelines
├── SECURITY.md            # Security policy
├── CODE_OF_CONDUCT.md     # Code of conduct
└── LICENSE                # License, including the commercial-use exception
```

This structure reflects the current repository contents. [cite:0]

## Development

```bash
git clone -b dev https://github.com/The-Vibe-Corp/Vibe.git
cd Vibe
```

`dev` is the default and integration branch of the repository; `-b dev` selects it explicitly and also applies when cloning a fork or mirror such as `github.com/m0p/Vibe`.

Vibe follows an incremental decoupling approach: the CLI and web API remain thin, domain logic is shared through services, file access is placed behind testable storage functions, and static frontend files remain separate from Python code.

Quality is supported by unit tests for domain logic, integration tests for APIs, storage, and process adapters, and browser tests for core workflows. Mocks do not replace browser or system acceptance checks.

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) and [`CONTRIBUTING.md`](./CONTRIBUTING.md) for details.

## Contributing

Contributions are welcome. Keep changes focused, clearly describe the problem they solve, and provide appropriate functional and technical evidence.

1. Fork the repository.
2. Create a branch: `git checkout -b feature/my-feature`.
3. Implement the change, including suitable tests.
4. Run the relevant tests and verification.
5. Open a pull request with a clear description and evidence.

See [`CONTRIBUTING.md`](./CONTRIBUTING.md) and [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for the full guidelines.

## Support

- **Bugs and feature requests:** [GitHub Issues](https://github.com/The-Vibe-Corp/Vibe/issues)
- **Security reports:** See [`SECURITY.md`](./SECURITY.md)
- **Code of conduct:** [`CODE_OF_CONDUCT.md`](./CODE_OF_CONDUCT.md)

## License

Vibe is licensed under the terms contained in [`LICENSE`](./LICENSE).

The license file remains unchanged and includes the existing exception for commercial use. For the binding license text and the exact terms and limits of that exception, see [`LICENSE`](./LICENSE).

---

<div align="center">

**Vibe** — Local control for AI-assisted software development.

</div>
