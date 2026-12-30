# Installation

Vibe is a locally operated development hub for AI-assisted software projects. Installation separates project source code, the installed application, and runtime data.

## Prerequisites

- Python 3.8 or newer
- Linux, Windows, or macOS
- Git, `tmux`, and `flock` (util-linux) for the full workflow
- `curl` for connectivity checks
- Optional: Docker, Podman, Toolbx, or Distrobox
- OpenCode for agent runs, installed with npm or as a system package (see [Set up OpenCode](OPENCODE.md))

Vibe determines actual support through diagnostics. It checks the operating system, containers, Python version, and optional tools. Missing optional components must not silently break core functionality.

The installer checks Python, Git, and the required system packages. When tools are missing, it shows copyable commands for the detected operating system and installs them only after consent. An example for Fedora is `sudo dnf install -y git tmux util-linux curl`; on Windows the installer names the matching `winget` commands and the npm package for OpenCode.

## Workspace and `$VIBE`

`$VIBE` identifies the **workspace**, not the Vibe source repository. It is where Vibe stores managed runtime data, settings, logs, backups, and status records. Project sources stay in their own development folders.

Example:

```bash
export VIBE="$HOME/vibe-workspace"
```

When `$VIBE` is not set, the installer proposes the documented default `~/vibe-workspace`:

- In interactive mode it shows the path and uses it only after you confirm it.
- In non-interactive mode it uses the default only with the explicit `--yes` flag, which `install-vibe.sh` passes.
- An existing `$VIBE` value or existing configuration always wins. Defaults never replace a configured workspace.

## Installer language

Vibe selects the installer language from the system: `LANG` on Linux and the UI language on Windows, falling back to English. The flag `--lang de|en` overrides this choice.

Commands, paths, provider names, and model IDs keep their original spelling in both languages.

## Install on Linux

The repository installer is `install-vibe.sh`. It is a compatible Linux entry point and invokes the cross-platform setup script, `scripts/setup-vibe.py`.

```bash
git clone -b dev https://github.com/The-Vibe-Corp/Vibe.git
cd Vibe

bash install-vibe.sh
```

`dev` is the default and integration branch of the repository; `-b dev` selects it explicitly and also applies when cloning a fork or mirror such as `github.com/m0p/Vibe`.

`$VIBE` is not required. The command installs or updates Vibe without prompts, uses the cloned repository as its source, and applies the workspace rules above. To select the installer language or skip the automatic start:

```bash
bash install-vibe.sh --lang de --no-start
```

When installation succeeds, the installer starts Vibe, waits for `/api/health`, and opens the browser at the setup assistant, `http://127.0.0.1:8787/#/setup`. The port follows `VIBE_UI_PORT`; loopback is the default bind address. If Vibe does not become ready, the completion message names the address to open manually and the installation still counts as successful.

At the end of the run the installer checks whether the launcher directory, `~/.local/bin`, is present in the caller's `PATH` (an exact comparison of normalized directory entries). If it is present, the next steps keep the bare `vibe list | vibe doctor | vibe ui` commands. If it is missing, the installer prints the next steps with the full, shell-quoted launcher path instead (for example `/home/<name>/.local/bin/vibe list`, `... doctor`, `... ui`) so they work by copy and paste, and prints a PATH hint with an `export PATH=<launcher-dir>:$PATH` line that takes effect immediately in the current shell plus instructions to add the directory permanently in `~/.profile` or `~/.bashrc`. The same hint applies to commands that `pip install --user` or npm with `--prefix ~/.local` places in `~/.local/bin`. The installer does not change shell profiles automatically.

## Install on Windows

Vibe provides `setup-vibe.cmd` as the Windows entry point and forwards all flags to the setup script.

```powershell
git clone -b dev https://github.com/The-Vibe-Corp/Vibe.git
cd Vibe
.\setup-vibe.cmd
```

`dev` is the default and integration branch of the repository; `-b dev` selects it explicitly and also applies when cloning a fork or mirror such as `github.com/m0p/Vibe`.

For example, `.\setup-vibe.cmd --lang en --no-start` selects English output and skips the automatic start. Python is bootstrapped through `winget` when it is missing.

## Headless and remote access

On a machine without a display or browser (for example a remote VM or a headless server), install with `--no-start` so the installer does not start the dashboard or open a browser:

```bash
bash install-vibe.sh --no-start
```

Start the dashboard separately with `vibe ui`. It binds to `127.0.0.1:8787` by default and is therefore not reachable from your own computer directly. Forward the port over SSH and open the dashboard locally:

```bash
ssh -L 8787:127.0.0.1:8787 user@vm
```

Then open `http://127.0.0.1:8787/` in the browser on your own computer.

For access from the local network, start the dashboard with `vibe ui --bind <IPv4-literal>`, for example `vibe ui --bind 192.168.1.20`. The bind address must be an IPv4 address literal (or `localhost`), not a DNS hostname or IPv6 address; an IP/CIDR allowlist can restrict clients, and loopback remains allowed. Set a dashboard password before exposing a network bind address. Public remote access to the dashboard over the internet is out of scope; use loopback with an SSH tunnel or a local network bind. See [Security](SECURITY.md) for the access rules and [Troubleshooting](TROUBLESHOOTING.md) for diagnostics.

`vibe ui` prints the dashboard URL with the access token in the fragment, for example `http://127.0.0.1:8787/#t=<token>`. The token is stored in `<workspace>/_logs/web.token` (or `$VIBE/_logs/web.token`; the default workspace is `~/vibe-workspace`) and is regenerated on every dashboard start. If you no longer have the terminal output, read the token from that file. Alternatively, set a login password with `vibe ui password set` (`vibe ui password status` shows whether one is set, `vibe ui password clear` removes it); the login form then accepts either the password or the token.

The same steps are summarized in the [README](../README.md#vibe-on-a-remote-vm-or-headless).

## The setup assistant

The setup assistant runs at `#/setup` and guides you through six steps: System check, OpenCode, Vibe agent, Security (sandbox), Development folder, Finish. It checks the actual environment on opening and when you return to the browser tab. The assistant shows no skip or reset controls; both actions stay available through `POST /api/setup` for scripts. Progress is stored server-side in the runtime data and contains no credentials.

<img src="features/GH-296-assistent.png" alt="Vibe setup assistant on desktop in English, showing the six steps from system check to finish" width="900">

*The setup assistant on desktop in English: the six steps from system check to finish, with the environment check in the main area.*

<img src="features/GH-296-assistent-de-mobil.png" alt="Vibe setup assistant at mobile width in German, showing the step list and the current step" width="320">

*The same assistant at mobile width in German (390 × 844 px): the step list and the current step wrap without horizontal scrolling.*

### 1. System check

The step shows `vibe doctor` in two groups: **mandatory** (for example Python, write access to the workspace, port, Git, OpenCode, and the `cryptography` Python package for encrypting new GitHub tokens; the vault key works independently of it) and **optional** (for example free disk space). Each failed row names a hint and a copyable remedy. The transition card separates **System packages (administrator rights)** from **User-local tools (without administrator rights)**: `pip` and `npm --prefix` commands do not appear under administrator rights, and a missing OpenCode gets exactly one install command matching the write permissions (with `--prefix ~/.local` when the global npm prefix is not writable). Missing system packages open a guided transition with the install command for the detected distribution, for example `sudo dnf install -y git tmux util-linux curl`. "Check again" re-reads the environment. `vibe doctor` CLI output is English by default: the heading, usage line, and status words `OK`/`FAIL`/`HINT` (failed optional checks use `HINT` instead of `FAIL`) remain English, while `--lang de` localizes only the entry labels and hints. The dashboard localizes the entries in the active UI language; in German, failed optional checks keep the `Hinweis` tag in the setup step and the environment overview shows `HINW`/`FEHL` pills (`HINT`/`FAIL` in English).

### 2. OpenCode

The step names OpenCode as the only harness and explains the division of work: Vibe plans, starts, and verifies; OpenCode does the programming. A status bar covers installed version (diagnostic only), provider access, and model. When `npm` is available, "Install now" runs the command matching the write permissions: `npm install -g @opencode/cli` when the global npm prefix is writable, otherwise directly `npm install -g @opencode/cli --prefix ~/.local` without a prior failed global attempt. Both are unpinned (latest version) and run after a consent dialog; while npm runs, the step notes the expected duration of 1–3 minutes. A real failure (non-zero exit) still shows the cause and original message. The separate button "Install locally (to ~/.local)" posts the `install_local` action and fixes `--prefix ~/.local` server-side. Any readable installed version is accepted without a tested-version warning. After a successful installation, the detected npm prefix bin (for a local install `~/.local/bin`) is prepended to the `PATH` of the dashboard process, and `vibe_harness.binary_path` and `vibe doctor` resolve `~/.local/bin` as well, so the launcher is recognized without a restart and agent runs and the private OpenCode server find the `opencode` command. If `npm` is missing, the step refers to the system package. Then connect a provider with an API key or an OAuth sign-in. A connected provider is enough: the model list is optional and collapsed by default behind *Models (optional)*, and only models from connected providers are selectable there. See [Set up OpenCode](OPENCODE.md) for both paths and token handling.

### 3. Vibe agent

The step creates the central vibe agent that works for all projects. It asks for name, model choice, and prompt in that order: enter a name, choose one of the usable models, then check the prompt. Once a model is chosen, the assistant prefills an editable template; no model is called to generate it. Vibe sets the technical fields itself and shows none of them as options: the agent is written as a `primary` agent with the full write and shell permission preset, the full subagent grant (`subagent * allow`), and the `vibe` role.

The step is required and counts as done only when a global agent holds the `vibe` role and has a model. Without a usable model, the step points back to the OpenCode step. `GET /api/setup/vibe_agent` returns the status and the usable models; `POST` validates the name, the model, and existing names before writing. An existing vibe agent is only displayed; rename, model, and prompt changes happen in the agent management view.

### 4. Security (sandbox)

The sandbox ensures that an agent can write only inside the project folder; reading and network access remain allowed. On Linux with bubblewrap the step checks, enables, or disables the sandbox for the selected project.

Without bubblewrap the step shows the copyable distribution install command and explains the prerequisites: the `bubblewrap` package and administrator rights (`sudo`). With sudo the command can be run; without admin rights an administrator or IT must install bubblewrap, and without admin help the sandbox cannot be activated. There is no user-local or container-based fallback: Podman and Docker are not used as a sandbox. The step also spells out the practical limits without a sandbox: agents run without a write boundary and may write anywhere the account has access, including `home`, other projects, and `.vibe` files; the `.vibe` protection and the write boundary for runs and package verification no longer apply; reading and network remain unrestricted even with a sandbox. On Windows, Vibe can run in WSL with bubblewrap installed there; on macOS there is currently no sandbox. Operating without a sandbox is a property of the system (missing bubblewrap), not of a test environment, and the ⚠ warning in the header remains until a sandbox is active — on an unavailable platform it is permanently visible as "Sandbox not available", even without consent. Continuing without a sandbox requires an explicit confirmation, which is stored with a timestamp.

For a clean end-to-end check on a fresh Fedora Cloud image, install `bubblewrap` with `sudo dnf install -y bubblewrap`, verify `bwrap --version` and `bwrap --ro-bind / / -- true`, then open the Security step and test `vibe sandbox <project> status`/`check`; repeat without sudo to observe the unavailable display and its persistence.

### 5. Development folder

The step adds the folders that contain your Git projects. It shows an example path for the detected operating system, scans only for Git repositories, and runs no project commands. Removing a folder from Vibe does not delete any files.

### 6. Finish

The last step gathers the optional next steps: a first project, work package, agent, or team are nice to have, not required. The step is done once the five required steps are done or skipped. Four buttons start guided, DOM-only tutorials through the real views: First project, First work package (available once a non-demo project exists), First agents, and First team. The tutorials send no request, write nothing, and start no run. "View demo" opens the read-only demo project and starts the demo tour right away.

When the security step reports that the sandbox is unavailable, Finish permanently shows a "Sandbox not available" status with the consequence that agents run without a write boundary and a button that opens the security step; the status does not disappear with consent or a completed security step.

The project form stays visible in the same step: a name (letters a–z, digits 0–9, and `-`) and a project type. "Create project" creates the project and leaves you in the finish step. Once a project exists, the work-package form appears below it: a title, a goal, and at least one acceptance criterion (one per line). "Insert template" fills the fields for the selected project type. The package is stored as a ticket in `.vibe/tickets.json`, and the assigned identifier is shown.

After these steps, configure `VERIFY_PACKAGE` and `VERIFY_FULL` in the project settings and start the run from the project view. Vibe shows live output and verification, then integrates the result through a merge or pull request.

## Container environments

Vibe supports operation in container environments. Diagnostics detect host/container mismatches, check write permissions, port availability, and required programs, and provide concrete, copyable remediation steps.

## Updates and rollback

Updates and rollbacks must preserve personal settings. Uninstallation must not remove projects or, by default, user data.

Important rules:

- Test changes to Vibe separately before updating the running installation.
- Do not overwrite the production instance during an agent run.
- Preserve existing `_toolchain` and `_logs` data during adoption.
- Do not replace personal configuration with shipped defaults.

## After installation

If the installer reports that `~/.local/bin` is not in your `PATH`, run the printed `export PATH=...` line in your current shell before using the commands, and add the directory to `~/.profile` or `~/.bashrc` for future shells. The profile is not modified automatically, and the same applies to tools installed by `pip install --user` or npm with `--prefix ~/.local`.

1. Start the local dashboard.
2. Add a development directory.
3. Review diagnostics.
4. Configure agents, models, and MCP servers as needed.
5. Create your first work package.

Removing a development directory from Vibe does not delete project files. Scanning a directory also does not run builds, installations, or project commands.
