# Set up OpenCode

OpenCode is the harness that Vibe uses to run agents. Vibe plans, starts, monitors, and verifies the work; OpenCode drives the AI models and does the programming. The setup assistant at `#/setup` asks for OpenCode only as the harness.

## Install

Install OpenCode with npm:

```bash
npm install -g @opencode/cli
```

If the global npm prefix is not writable (typical without sudo), install
user-locally instead:

```bash
npm install -g @opencode/cli --prefix ~/.local
```

This places the `opencode` command in `~/.local/bin`. The installer detects the
read-only prefix and prints the prefixed command (it installs dependencies only
with `--install-deps` or the interactive prompt). In the setup assistant,
*Install now* chooses the command matching the write permissions: global
`npm install -g @opencode/cli` when the global npm prefix is writable, otherwise
directly `npm install -g @opencode/cli --prefix ~/.local` without a prior failed
global attempt. Both are unpinned (latest `@opencode/cli`) and run after a
consent dialog; while npm runs, the setup assistant notes the expected duration
of 1–3 minutes. Alongside it, the separate *Install locally (to ~/.local)*
button fixes `--prefix ~/.local` server-side. A real failure (non-zero exit)
still shows the cause and original message; if `npm` is missing, the step refers
to the system package. After a successful install, `_run_install` prepends the
detected npm prefix bin (for a local install `~/.local/bin`) to the `PATH` of
that dashboard process, so agent runs and the private OpenCode server started by
it find the command; `vibe_harness.binary_path` finds `opencode` in `PATH` or
`<HOME>/.local/bin`, and `vibe doctor` resolves `~/.local/bin` as well, so the
installation is recognized as installed without a restart. The installer does
the same PATH prepend for the rest of the setup run. The prepend is
process-local: add `~/.local/bin` to `PATH` in your shell profile for CLI
invocations such as `vibe run` in a new terminal, or after a dashboard restart.

Alternatively, install the system package provided by your distribution. Check the installed version:

```bash
opencode --version
```

If an older 1.x installation is present, remove the legacy package first:
both packages provide the same `opencode` command, so npm refuses to
overwrite it.

```bash
npm uninstall -g opencode-ai
npm install -g @opencode/cli
```

Vibe probes the version at startup and in `vibe doctor` for diagnostics. Any readable version is used; Vibe does not compare it against a tested or pinned version and shows no deviation warning. Without a readable version Vibe does not start OpenCode, does not list models, and does not run writing MCP actions. Upstream documentation is available at <https://opencode.ai/docs/>.

## Connect a provider

OpenCode needs access to at least one model provider. During first start, the OpenCode step offers a searchable provider explorer: search or choose a provider, then paste the API key from that provider's account. The list comes from OpenCode's local models.dev cache (`$XDG_CACHE_HOME/opencode/models.json`, then `$HOME/.cache/opencode/models.json`) with an embedded fallback when no cache exists; catalog names keep their original spelling and are never translated. Vibe supports two connection paths:

- **API key through the Vibe vault.** In the setup explorer, enter the key for the chosen provider; Vibe stores it encrypted in the vault. The CLI remains available: `vibe keys add <name> --provider <provider>` reads the key with hidden input and stores it encrypted; `vibe keys select <name>` selects it, and the next sync (setup selection or check, model refresh, or run start) registers it with the installed OpenCode. Do not pass the secret as `--secret` on the command line.
- **OAuth sign-in through OpenCode.** Run `opencode auth login` (or `/connect` inside OpenCode) and complete the provider's sign-in. Vibe does not perform the OAuth login itself; it reads the existing connection with `opencode auth list`.

Selecting a vault key registers it on the next sync as a Vibe-labelled credential in the installed OpenCode credential store and keeps it registered while it stays selected; OpenCode lists a provider's models only when such a credential exists. "Connected" means OpenCode itself reports the provider through `opencode auth list`; a key merely selected in the vault is not connected. A sync removes all existing Vibe-labelled store credentials before importing the current key, so switching keys replaces them when the new key is selected in the setup step or synced. Removing a key with `vibe keys remove <name>` unregisters its provider, and `python3 bin/vibe_keys.py sync-reset --state <state>` removes all Vibe store credentials. The runner's post-run cleanup passes `--keep-store`, so the selected registration survives a run while Vibe's own `auth.json` entry and session file are cleared. Older OpenCode versions without `auth import` keep the legacy `auth.json` entry; when a server URL is configured, Vibe falls back to `POST /api/credential` if the store import is unsupported or fails.

After connecting, the OpenCode step is ready; choosing a model is optional. The optional model list in the assistant's OpenCode step (`#/setup/opencode`) is collapsed by default, and `vibe models` lists the available models. Only models from connected providers are selectable; other providers stay disabled with a reason.

## Sandbox and OAuth tokens

- With an active sandbox, an expired OAuth token may not be renewable. An API key in the vault is more robust for unattended runs.
- OAuth tokens and API keys stay outside the repository. Vibe stores keys encrypted in its runtime data and never writes them to project files, agent files, logs, error messages, or command-line arguments.
- Provider names and model IDs keep their original spelling and are never translated.

See also [Installation](INSTALLATION.md), [Models](MODELS.md), and [Security](SECURITY.md).
